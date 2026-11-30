"""Upvotes and discussion on shared decks; private decks stay visible only to owners."""
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_session
from recall_db.models import Deck, DeckComment, DeckUpvote, User, UserProfile

router = APIRouter(prefix="/api", tags=["community"])


def vote_count():
    return select(func.count()).where(DeckUpvote.deck_id == Deck.id).correlate(Deck).scalar_subquery()


def comment_count():
    return select(func.count()).where(DeckComment.deck_id == Deck.id).correlate(Deck).scalar_subquery()


def accessible_deck(session: Session, deck_id: int, user: User) -> Deck:
    deck = session.get(Deck, deck_id)
    if deck is None or (not deck.is_public and deck.user_id != user.id):
        raise HTTPException(404, "Deck not found.")
    return deck


class CommunityOut(BaseModel):
    upvote_count: int
    comment_count: int
    upvoted: bool
    can_moderate: bool
    is_public: bool


def summary(session: Session, deck: Deck, user: User) -> CommunityOut:
    return CommunityOut(
        upvote_count=session.scalar(select(func.count()).where(DeckUpvote.deck_id == deck.id)),
        comment_count=session.scalar(select(func.count()).where(DeckComment.deck_id == deck.id)),
        upvoted=session.get(DeckUpvote, (deck.id, user.id)) is not None,
        can_moderate=deck.user_id == user.id,
        is_public=deck.is_public,
    )


@router.get("/decks/{deck_id}/community", response_model=CommunityOut)
def get_community(deck_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_user)):
    return summary(session, accessible_deck(session, deck_id, user), user)


@router.put("/decks/{deck_id}/upvote", response_model=CommunityOut)
def upvote(deck_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_user)):
    deck = accessible_deck(session, deck_id, user)
    if not deck.is_public:
        raise HTTPException(409, "Publish the deck before upvoting it.")
    if session.get(DeckUpvote, (deck_id, user.id)) is None:
        session.add(DeckUpvote(deck_id=deck_id, user_id=user.id))
        try:
            session.commit()
        except IntegrityError:
            # A repeated click from another tab is still a single vote.
            session.rollback()
            if session.get(DeckUpvote, (deck_id, user.id)) is None:
                raise
    return summary(session, deck, user)


@router.delete("/decks/{deck_id}/upvote", response_model=CommunityOut)
def remove_upvote(deck_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_user)):
    deck = accessible_deck(session, deck_id, user)
    session.execute(delete(DeckUpvote).where(DeckUpvote.deck_id == deck_id, DeckUpvote.user_id == user.id))
    session.commit()
    return summary(session, deck, user)


class CommentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class CommentOut(BaseModel):
    id: int
    body: str
    created_at: datetime
    username: str | None
    display_name: str
    avatar_url: str | None
    can_delete: bool


class CommentsOut(BaseModel):
    comments: list[CommentOut]
    total: int
    has_more: bool


def comment_out(comment: DeckComment, profile: UserProfile | None, deck: Deck, user: User) -> CommentOut:
    return CommentOut(
        id=comment.id, body=comment.body, created_at=comment.created_at,
        username=profile.username if profile else None,
        display_name=(profile.display_name or profile.username) if profile else "Recall member",
        avatar_url=profile.avatar_url if profile else None,
        can_delete=comment.user_id == user.id or deck.user_id == user.id,
    )


@router.get("/decks/{deck_id}/comments", response_model=CommentsOut)
def list_comments(
    deck_id: int, limit: int = Query(default=20, ge=1, le=50), offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session), user: User = Depends(get_current_user),
):
    deck = accessible_deck(session, deck_id, user)
    rows = session.execute(select(DeckComment, UserProfile)
        .outerjoin(UserProfile, UserProfile.user_id == DeckComment.user_id)
        .where(DeckComment.deck_id == deck_id)
        .order_by(DeckComment.created_at.desc(), DeckComment.id.desc()).offset(offset).limit(limit)).all()
    total = session.scalar(select(func.count()).where(DeckComment.deck_id == deck_id))
    return CommentsOut(comments=[comment_out(c, p, deck, user) for c, p in rows],
                       total=total, has_more=offset + len(rows) < total)


@router.post("/decks/{deck_id}/comments", status_code=201, response_model=CommentOut)
def add_comment(deck_id: int, body: CommentIn, session: Session = Depends(get_session), user: User = Depends(get_current_user)):
    deck = accessible_deck(session, deck_id, user)
    if not deck.is_public:
        raise HTTPException(409, "Publish the deck before commenting.")
    comment = DeckComment(deck_id=deck_id, user_id=user.id, body=body.body)
    session.add(comment)
    session.commit()
    return comment_out(comment, session.get(UserProfile, user.id), deck, user)


@router.delete("/decks/{deck_id}/comments/{comment_id}", status_code=204)
def delete_comment(deck_id: int, comment_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_user)):
    deck = accessible_deck(session, deck_id, user)
    comment = session.get(DeckComment, comment_id)
    if comment is None or comment.deck_id != deck_id:
        raise HTTPException(404, "Comment not found.")
    if comment.user_id != user.id and deck.user_id != user.id:
        raise HTTPException(403, "Only the author or deck owner can remove a comment.")
    session.delete(comment)
    session.commit()
    return Response(status_code=204)
