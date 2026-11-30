"""Read-only study queues and per-card tags. Practice never changes reviews.

The Study page calls a card's tags "labels". They are the same ``CardTag`` rows that
generation, CSV import and the deck editor write, so a tag shows up everywhere.
"""

from datetime import datetime, timedelta
from typing import Literal
import unicodedata

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import and_, case, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import reviews
from app.deps import get_current_user, get_session
from app.quiz_questions import question_data
from recall_db.models import COLORS, CardImage, CardReviewState, CardTag, Deck, Flashcard, Review, User

router = APIRouter(prefix="/api", tags=["study"])


def normalize_label(value: str) -> str:
    value = " ".join(unicodedata.normalize("NFKC", value).split()).casefold()
    if not value or len(value) > 40 or "," in value:
        raise ValueError("Labels must contain 1–40 characters and no commas.")
    return value


class ColoredLabel(BaseModel):
    name: str
    color: str = "blue"

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return normalize_label(value)

    @field_validator("color")
    @classmethod
    def clean_color(cls, value: str) -> str:
        if value not in COLORS:
            raise ValueError("Unknown label color.")
        return value


class LabelsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    labels: list[str | ColoredLabel] = Field(max_length=10)

    @field_validator("labels")
    @classmethod
    def clean_labels(cls, labels):
        result = {}
        for label in labels:
            name = normalize_label(label) if isinstance(label, str) else label.name
            result[name] = name if isinstance(label, str) else label
        return [result[name] for name in sorted(result)]


class StudyImage(BaseModel):
    """Image metadata only. The bytes are served by GET /api/images/{id}."""
    id: int
    side: str


class StudyCard(BaseModel):
    id: int
    deck_id: int
    deck_title: str
    question: str
    answer: str
    quiz_ready: bool
    labels: list[str]
    images: list[StudyImage] = []
    due_at: datetime | None
    status: Literal["new", "due", "upcoming"]


class StudyQueue(BaseModel):
    cards: list[StudyCard]
    total: int
    offset: int
    limit: int


@router.get("/labels", response_model=list[str] | list[ColoredLabel])
def list_labels(
    response: Response,
    colors: bool = False,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    response.headers["Cache-Control"] = "no-store"
    if colors:
        rows = session.execute(select(CardTag.name, CardTag.color).join(Flashcard).join(Deck)
            .where(Deck.user_id == user.id).order_by(CardTag.name, CardTag.flashcard_id)).all()
        unique = {}
        for name, color in rows:
            unique.setdefault(name, ColoredLabel(name=name, color=color))
        return list(unique.values())
    return session.scalars(
        select(CardTag.name).join(Flashcard).join(Deck)
        .where(Deck.user_id == user.id).distinct().order_by(CardTag.name)
    ).all()


@router.put("/flashcards/{card_id}/labels", response_model=LabelsIn)
def set_labels(
    card_id: int, body: LabelsIn,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    card = session.scalar(select(Flashcard).join(Deck).where(
        Flashcard.id == card_id, Deck.user_id == user.id
    ))
    if card is None:
        raise HTTPException(404, "Flashcard not found.")
    # Plain-string labels keep the color this tag already has elsewhere in the deck.
    deck_colors = dict(session.execute(
        select(CardTag.name, func.min(CardTag.color)).join(Flashcard)
        .where(Flashcard.deck_id == card.deck_id).group_by(CardTag.name)
    ).all())
    try:
        session.execute(delete(CardTag).where(CardTag.flashcard_id == card.id))
        session.add_all([CardTag(flashcard_id=card.id,
            name=label if isinstance(label, str) else label.name,
            color=deck_colors.get(label, "blue") if isinstance(label, str) else label.color)
            for label in body.labels])
        # Tags are part of the deck: make open deck editors reload instead of overwriting.
        session.execute(update(Deck).where(Deck.id == card.deck_id).values(version=Deck.version + 1))
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Labels changed. Reload and try again.") from exc
    return body


@router.get("/study/cards", response_model=StudyQueue)
def study_cards(
    response: Response,
    mode: Literal["due", "practice", "difficult"] = "due",
    deck_id: int | None = Query(default=None, gt=0),
    label: str | None = Query(default=None, max_length=100),
    deck_ids: list[int] | None = Query(default=None, max_length=50),
    labels: list[str] | None = Query(default=None, max_length=30),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    response.headers["Cache-Control"] = "no-store"
    selected_decks = set(deck_ids or []) | ({deck_id} if deck_id is not None else set())
    if any(value <= 0 for value in selected_decks):
        raise HTTPException(422, "Deck IDs must be positive integers.")
    if selected_decks:
        owned = set(session.scalars(select(Deck.id).where(
            Deck.id.in_(selected_decks), Deck.user_id == user.id
        )).all())
        if owned != selected_decks:
            raise HTTPException(404, "One or more decks are unavailable. Update your selection.")
    try:
        selected_labels = {normalize_label(value) for value in (labels or []) + ([label] if label is not None else [])}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    now = reviews._now()
    statement = select(Flashcard, Deck.title, CardReviewState).join(Deck).outerjoin(
        CardReviewState, and_(
            CardReviewState.flashcard_id == Flashcard.id,
            CardReviewState.user_id == user.id,
        )
    ).where(Deck.user_id == user.id)
    if selected_decks:
        statement = statement.where(Deck.id.in_(selected_decks))
    if selected_labels:
        statement = statement.where(select(CardTag.flashcard_id).where(
            CardTag.flashcard_id == Flashcard.id, CardTag.name.in_(selected_labels)
        ).exists())
    if mode == "due":
        statement = statement.where(or_(
            CardReviewState.due_at.is_(None), CardReviewState.due_at <= now
        ))
    if mode == "difficult":
        difficult_cards = select(Review.flashcard_id).where(
            Review.user_id == user.id,
            Review.created_at >= now - timedelta(days=30),
            Review.rating.in_(("Again", "Hard")),
        ).group_by(Review.flashcard_id).having(func.count() >= 2)
        statement = statement.where(Flashcard.id.in_(difficult_cards))
    total = session.scalar(select(func.count()).select_from(statement.subquery()))
    # Oldest due first, then new cards, then future cards in practice mode.
    priority = case(
        (CardReviewState.due_at <= now, 0),
        (CardReviewState.due_at.is_(None), 1), else_=2,
    )
    rows = session.execute(statement.order_by(
        priority, CardReviewState.due_at, Flashcard.id
    ).offset(offset).limit(limit)).all()
    ids = [card.id for card, _, _ in rows]
    labels_by_card: dict[int, list[str]] = {card_id: [] for card_id in ids}
    if ids:
        for card_id, name in session.execute(select(CardTag.flashcard_id, CardTag.name)
                .where(CardTag.flashcard_id.in_(ids)).order_by(CardTag.name)):
            labels_by_card[card_id].append(name)
    # image ids and sides for these cards, load bytes
    images_by_card: dict[int, list[StudyImage]] = {card_id: [] for card_id in ids}
    if ids:
        for image_id, card_id, side in session.execute(
            select(CardImage.id, CardImage.flashcard_id, CardImage.side)
            .where(CardImage.flashcard_id.in_(ids)).order_by(CardImage.id)
        ):
            images_by_card[card_id].append(StudyImage(id=image_id, side=side))
    cards = []
    for card, title, state in rows:
        due = reviews._stored_utc(state.due_at) if state else None
        cards.append(StudyCard(
            id=card.id, deck_id=card.deck_id, deck_title=title,
            question=card.question, answer=card.answer, labels=labels_by_card[card.id],
            images=images_by_card[card.id],
            quiz_ready=question_data(card) is not None,
            due_at=due, status="new" if due is None else "due" if due <= now else "upcoming",
        ))
    return StudyQueue(cards=cards, total=total or 0, offset=offset, limit=limit)