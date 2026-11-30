
"""Public profiles for Recall users."""

import re

from fastapi import APIRouter, Depends, HTTPException, Query, File, UploadFile, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_session
from app.community import vote_count, comment_count
from typing import Literal
from recall_db.models import Deck, Flashcard, User, UserProfile
from uuid import uuid4
from app.images import sniff, MAX_BYTES
from recall_db.models import UserAvatar

router = APIRouter(prefix="/api", tags=["profiles"])


# ---------- Response models ----------

class ProfileDeck(BaseModel):
    id: int
    title: str
    description: str
    subject: str
    card_count: int


class ProfileResponse(BaseModel):
    username: str
    display_name: str
    bio: str
    avatar_url: str | None
    public_decks: list[ProfileDeck]


class ProfileUpdate(BaseModel):
    username: str | None = Field(default=None, min_length=3, max_length=30)
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    bio: str | None = Field(default=None, max_length=300)

    @field_validator("username")
    @classmethod
    def validate_username(cls, value):
        if value is None:
            return value

        value = value.strip().lower()

        if not re.fullmatch(r"[a-z0-9_]{3,30}", value):
            raise ValueError(
                "Username must contain only lowercase letters, "
                "numbers, and underscores."
            )

        # Reserve automatically assigned usernames.
        if re.fullmatch(r"user_\d+", value):
            raise ValueError("This username format is reserved.")

        return value

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, value):
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("Display name cannot be empty.")
        return value

    @field_validator("bio")
    @classmethod
    def clean_bio(cls, value):
        return value.strip() if value is not None else None


# ---------- Helpers ----------

def get_or_create_profile(session: Session, user: User):
    profile = session.get(UserProfile, user.id)

    if profile is None:
        profile = UserProfile(
            user_id=user.id,
            username=f"user_{user.id}",
            display_name=f"Recall User {user.id}",
            bio="",
        )
        session.add(profile)

        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            # Another request may have created this profile.
            profile = session.get(UserProfile, user.id)
            if profile is None:
                raise HTTPException(
                    409, "Could not initialize profile."
                )

    return profile


def build_profile_response(
    session: Session, profile: UserProfile
):
    rows = session.execute(
        select(
            Deck.id,
            Deck.title,
            Deck.description,
            Deck.subject,
            func.count(Deck.flashcards.property.mapper.class_.id)
                .label("card_count"),
        )
        .outerjoin(Deck.flashcards)
        .where(
            Deck.user_id == profile.user_id,
            Deck.is_public.is_(True),
        )
        .group_by(
            Deck.id,
            Deck.title,
            Deck.description,
            Deck.subject,
        )
        .order_by(Deck.created_at.desc(), Deck.id.desc())
    ).all()

    return ProfileResponse(
        username=profile.username,
        display_name=profile.display_name,
        bio=profile.bio,
        avatar_url=profile.avatar_url,
        public_decks=[
            ProfileDeck(**dict(row._mapping))
            for row in rows
        ],
    )


# ---------- API endpoints ----------

@router.get("/me/profile", response_model=ProfileResponse)
def get_my_profile(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    profile = get_or_create_profile(session, user)
    return build_profile_response(session, profile)


@router.patch("/me/profile", response_model=ProfileResponse)
def update_my_profile(
    body: ProfileUpdate,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    profile = get_or_create_profile(session, user)

    updates = body.model_dump(exclude_unset=True)

    for field, value in updates.items():
        if value is None:
            raise HTTPException(
                422, f"{field} cannot be null."
            )
        setattr(profile, field, value)

    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            409, "Username is already taken."
        )

    return build_profile_response(session, profile)


@router.get(
    "/users/{username}",
    response_model=ProfileResponse,
)
def get_public_profile(
    username: str,
    session: Session = Depends(get_session),
):
    profile = session.scalar(
        select(UserProfile).where(
            UserProfile.username == username.lower()
        )
    )

    if profile is None:
        raise HTTPException(404, "Profile not found.")

    return build_profile_response(session, profile)


# Discovery endpoints power the two tabs within Explore.
# Anonymous users may browse profiles and public deck metadata; private decks
# and account email addresses are never included.

class UserSearchResult(BaseModel):
    username: str
    display_name: str
    bio: str
    avatar_url: str | None
    public_deck_count: int


class DiscoverDeck(ProfileDeck):
    upvote_count: int
    comment_count: int
    creator_username: str | None
    creator_display_name: str | None
    creator_avatar_url: str | None


@router.get("/discover/users", response_model=list[UserSearchResult])
def discover_users(
    q: str = Query(default="", max_length=100),
    session: Session = Depends(get_session),
):
    term = q.strip().lstrip("@").lower()
    count_subquery = (
        select(Deck.user_id, func.count(Deck.id).label("total"))
        .where(Deck.is_public.is_(True))
        .group_by(Deck.user_id)
        .subquery()
    )
    stmt = (
        select(UserProfile, func.coalesce(count_subquery.c.total, 0))
        .outerjoin(count_subquery, count_subquery.c.user_id == UserProfile.user_id)
    )
    if term:
        pattern = "%" + term.replace("%", r"\%").replace("_", r"\_") + "%"
        stmt = stmt.where(
            UserProfile.username.ilike(pattern, escape="\\") |
            UserProfile.display_name.ilike(pattern, escape="\\")
        )
    rows = session.execute(stmt.order_by(UserProfile.username).limit(50)).all()
    return [UserSearchResult(
        username=profile.username,
        display_name=profile.display_name,
        bio=profile.bio,
        avatar_url=profile.avatar_url,
        public_deck_count=count,
    ) for profile, count in rows]


@router.get("/discover/decks", response_model=list[DiscoverDeck])
def discover_decks(
    q: str = Query(default="", max_length=100),
    sort: Literal["newest", "upvotes"] = "newest",
    session: Session = Depends(get_session),
):
    stmt = (
        select(
            Deck.id, Deck.title, Deck.description, Deck.subject,
            vote_count().label("upvote_count"), comment_count().label("comment_count"),
            func.count(Flashcard.id).label("card_count"),
            UserProfile.username.label("creator_username"),
            UserProfile.display_name.label("creator_display_name"),
            UserProfile.avatar_url.label("creator_avatar_url"),
        )
        .outerjoin(Flashcard, Flashcard.deck_id == Deck.id)
        .outerjoin(UserProfile, UserProfile.user_id == Deck.user_id)
        .where(Deck.is_public.is_(True))
        .group_by(Deck.id, Deck.title, Deck.description, Deck.subject,
                  UserProfile.username, UserProfile.display_name, UserProfile.avatar_url)
    )
    term = q.strip()
    if term:
        pattern = "%" + term.replace("%", r"\%").replace("_", r"\_") + "%"
        stmt = stmt.where(
            Deck.title.ilike(pattern, escape="\\") |
            Deck.description.ilike(pattern, escape="\\") |
            Deck.subject.ilike(pattern, escape="\\") |
            UserProfile.username.ilike(pattern, escape="\\") |
            UserProfile.display_name.ilike(pattern, escape="\\")
        )
    ordering = [Deck.created_at.desc(), Deck.id.desc()]
    if sort == "upvotes":
        ordering.insert(0, vote_count().desc())
    return [DiscoverDeck(**dict(row._mapping)) for row in
            session.execute(stmt.order_by(*ordering).limit(100))]
@router.post("/me/avatar", response_model=ProfileResponse)
def upload_avatar(
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    data = file.file.read(MAX_BYTES + 1)

    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Image must be under 5 MB.")

    content_type = sniff(data)

    if content_type is None:
        raise HTTPException(422, "Use a PNG, JPG, or WEBP image.")

    profile = get_or_create_profile(session, user)
    avatar = session.get(UserAvatar, user.id)

    if avatar is None:
        avatar = UserAvatar(
            user_id=user.id,
            content_type=content_type,
            data=data,
        )
        session.add(avatar)
    else:
        avatar.content_type = content_type
        avatar.data = data

    profile.avatar_url = (
        f"/api/users/{user.id}/avatar?v={uuid4().hex}"
    )

    session.commit()

    return build_profile_response(session, profile)


@router.get("/users/{user_id}/avatar")
def get_avatar(
    user_id: int,
    session: Session = Depends(get_session),
):
    avatar = session.get(UserAvatar, user_id)

    if avatar is None:
        raise HTTPException(404, "Avatar not found.")

    return Response(
        content=avatar.data,
        media_type=avatar.content_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.delete("/me/avatar", response_model=ProfileResponse)
def delete_avatar(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    profile = get_or_create_profile(session, user)
    avatar = session.get(UserAvatar, user.id)

    if avatar is not None:
        session.delete(avatar)

    profile.avatar_url = None
    session.commit()

    return build_profile_response(session, profile)