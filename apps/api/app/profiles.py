
"""Public profiles for Recall users."""

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_session
from recall_db.models import Deck, User, UserProfile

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
