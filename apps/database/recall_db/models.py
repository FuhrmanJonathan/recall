from datetime import date, datetime, time

from sqlalchemy import (CheckConstraint, Date, DateTime, Float, ForeignKey, Integer,
    JSON, LargeBinary, String, Text, Time, UniqueConstraint, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from recall_db.database import Base


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))

    profile: Mapped["UserProfile | None"] = relationship(
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )

    decks: Mapped[list["Deck"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan"
    )
    sessions: Mapped[list["AuthSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

class UserProfile(Base):

    __tablename__ = "user_profiles"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )

    username: Mapped[str] = mapped_column(
        String(30),
        unique=True,
        index=True,
        nullable=False,
    )

    display_name: Mapped[str] = mapped_column(
        String(100),
        default="",
        server_default="",
        nullable=False,
    )

    bio: Mapped[str] = mapped_column(
        Text,
        default="",
        server_default="",
        nullable=False,
    )

    avatar_url: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    user: Mapped["User"] = relationship(
        "User",
        back_populates="profile",
    )


class AuthSession(TimestampMixin, Base):
    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    expires_at: Mapped[int] = mapped_column(index=True)

    user: Mapped[User] = relationship(back_populates="sessions")


class GoogleIdentity(Base):
    __tablename__ = "google_identities"

    subject: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )


class GoogleLoginChallenge(Base):
    __tablename__ = "google_login_challenges"

    nonce_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[int] = mapped_column(index=True)


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    expires_at: Mapped[int] = mapped_column(index=True)


class DeckGroup(TimestampMixin, Base):
    __tablename__ = "deck_groups"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))


class Deck(TimestampMixin, Base):
    __tablename__ = "decks"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    group_id: Mapped[int | None] = mapped_column(ForeignKey("deck_groups.id", ondelete="SET NULL"), nullable=True)
    is_public: Mapped[bool] = mapped_column(
        default=False, server_default="0", nullable=False
    )
    description: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    subject: Mapped[str] = mapped_column(
        String(100), default="", server_default="", nullable=False
    )
    version: Mapped[int] = mapped_column(default=1, server_default="1")

    owner: Mapped[User] = relationship(back_populates="decks")
    flashcards: Mapped[list["Flashcard"]] = relationship(
        back_populates="deck", cascade="all, delete-orphan")
    labels: Mapped[list["DeckLabel"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, lazy="selectin")
    source: Mapped["DeckSource | None"] = relationship(
        cascade="all, delete-orphan", passive_deletes=True)


class DeckSource(Base):
    """The notes a generated deck was made from, kept so cards can point back into them.

    Text and Word notes keep their cleaned text. PDFs and photos keep the original file
    (served by GET /api/decks/{id}/source/file) because the model read those directly.
    """
    __tablename__ = "deck_sources"

    deck_id: Mapped[int] = mapped_column(
        ForeignKey("decks.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))  # "text", "docx", "pdf" or "image"
    filename: Mapped[str] = mapped_column(String(255), default="")
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)


class LectureSource(Base):
    """Additional lecture notes, kept separately so existing card sources stay intact."""
    __tablename__ = "lecture_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    deck_id: Mapped[int] = mapped_column(ForeignKey("decks.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    filename: Mapped[str] = mapped_column(String(255), default="")
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)


class DeckUpvote(TimestampMixin, Base):
    __tablename__ = "deck_upvotes"
    deck_id: Mapped[int] = mapped_column(ForeignKey("decks.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)


class DeckComment(TimestampMixin, Base):
    __tablename__ = "deck_comments"
    id: Mapped[int] = mapped_column(primary_key=True)
    deck_id: Mapped[int] = mapped_column(ForeignKey("decks.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    body: Mapped[str] = mapped_column(String(1000))


class Flashcard(TimestampMixin, Base):
    __tablename__ = "flashcards"

    id: Mapped[int] = mapped_column(primary_key=True)
    deck_id: Mapped[int] = mapped_column(
        ForeignKey("decks.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    # Set when generation (e.g. from a hard-to-read photo) was unsure about this card; cleared once the student edits it.
    needs_review: Mapped[bool] = mapped_column(default=False, server_default="0")
    # Key term hidden in the fill-in-the-blank quiz, picked when the card was generated.
    # Cards without a valid saved blank cannot be used in a quiz.
    cloze_blank: Mapped[str | None] = mapped_column(Text, nullable=True)
    lecture_source_id: Mapped[int | None] = mapped_column(
        ForeignKey("lecture_sources.id", ondelete="SET NULL"), nullable=True)
    # Word-for-word passage of the uploaded notes this card was generated from, so a
    # student who misses the card can jump back to it. None for hand-made/older cards.
    source_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 1-based PDF page of the excerpt, when known.
    source_page: Mapped[int | None] = mapped_column(Integer, nullable=True)

    deck: Mapped[Deck] = relationship(back_populates="flashcards")
    quiz_question: Mapped["QuizQuestion | None"] = relationship(
        back_populates="card", cascade="all, delete-orphan", lazy="selectin")
    images: Mapped[list["CardImage"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, lazy="selectin")
    tags: Mapped[list["CardTag"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, lazy="selectin")
    


class QuizQuestion(Base):
    """An editable quiz question independent of the card's study content."""
    __tablename__ = "quiz_questions"
    flashcard_id: Mapped[int] = mapped_column(ForeignKey("flashcards.id", ondelete="CASCADE"), primary_key=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    context: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(default=1)
    card: Mapped[Flashcard] = relationship(back_populates="quiz_question")


class QuizRun(TimestampMixin, Base):
    """Frozen questions and completed results, independent of mutable source cards."""

    __tablename__ = "quiz_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("quiz_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    mode: Mapped[str] = mapped_column(String(16))  # cards / missed / repeat
    request_hash: Mapped[str] = mapped_column(String(64))
    # IDs inside the snapshots are provenance, not foreign keys: deleting a card
    # must not delete a learner's past answers.
    exercises: Mapped[list[dict]] = mapped_column(JSON)
    attempts: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class StudyActivity(Base):
    __tablename__ = "study_activity"

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True
    )

    study_date: Mapped[date] = mapped_column(
        Date, nullable=False
    )

    cards_reviewed: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("user_id", "study_date"),
    )


class DailyStudyGoal(Base):
    __tablename__ = "daily_study_goals"
    __table_args__ = (CheckConstraint("target >= 1 AND target <= 1000"),)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    target: Mapped[int] = mapped_column(Integer, default=20)
    timezone: Mapped[str] = mapped_column(String(100), default="UTC")


class ReminderPreference(Base):
    __tablename__ = "reminder_preferences"

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True
    )

    reminder_type: Mapped[str] = mapped_column(
        String(20), default="none"
    )

    reminder_time: Mapped[time] = mapped_column(Time)

    timezone: Mapped[str] = mapped_column(
        String(50), default="America/New_York"
    )

    scheduled_days: Mapped[str] = mapped_column(
        String(30), default=""
    )
class Review(TimestampMixin, Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    flashcard_id: Mapped[int] = mapped_column(
        ForeignKey("flashcards.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    rating: Mapped[str] = mapped_column(String(10))  # Again/Hard/Good/Easy


class CardLabel(Base):
    """Legacy per-card labels. Unused: create_tables() moves any rows into card_tags."""
    __tablename__ = "card_labels"
    flashcard_id: Mapped[int] = mapped_column(
        ForeignKey("flashcards.id", ondelete="CASCADE"), primary_key=True
    )
    name: Mapped[str] = mapped_column(String(40), primary_key=True, index=True)
    color: Mapped[str] = mapped_column(String(20), default="blue", server_default="blue")


COLORS = ("gray", "red", "orange", "yellow", "green", "teal", "blue", "purple", "pink")
class DeckLabel(Base):
    """Topic label on a whole deck. Same name = same color across a user's decks."""
    __tablename__ = "deck_labels"
    deck_id: Mapped[int] = mapped_column(ForeignKey("decks.id", ondelete="CASCADE"), primary_key=True)
    name: Mapped[str] = mapped_column(String(40), primary_key=True, index=True)
    color: Mapped[str] = mapped_column(String(20), default="blue", server_default="blue")

class CardTag(Base):
    """Tag on one card. Scoped by the card's deck: 'ch.3' in two decks are different tags."""
    __tablename__ = "card_tags"
    flashcard_id: Mapped[int] = mapped_column(ForeignKey("flashcards.id", ondelete="CASCADE"), primary_key=True)
    name: Mapped[str] = mapped_column(String(40), primary_key=True, index=True)
    color: Mapped[str] = mapped_column(String(20), default="blue", server_default="blue")

class CardReviewState(Base):
    """Current scheduling state, separate from the append-only review history."""

    __tablename__ = "card_review_states"
    __table_args__ = (
        CheckConstraint("repetitions >= 0"),
        CheckConstraint("interval_days >= 0"),
        CheckConstraint("ease_factor >= 1.3"),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    flashcard_id: Mapped[int] = mapped_column(
        ForeignKey("flashcards.id", ondelete="CASCADE"), primary_key=True
    )
    repetitions: Mapped[int] = mapped_column(default=0)
    interval_days: Mapped[int] = mapped_column(default=0)
    ease_factor: Mapped[float] = mapped_column(Float, default=2.5)
    last_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    version: Mapped[int] = mapped_column(default=1)

    # Reject concurrent updates based on the same old state.
    __mapper_args__ = {"version_id_col": version}


class NoteUpload(TimestampMixin, Base):
    """Original notes saved without invoking OCR or flashcard generation."""

    __tablename__ = "note_uploads"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    filename: Mapped[str] = mapped_column(String(255))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    
class CardImage(TimestampMixin, Base):
    __tablename__ = "card_images"

    id: Mapped[int] = mapped_column(primary_key=True)
    flashcard_id: Mapped[int] = mapped_column(
        ForeignKey("flashcards.id", ondelete="CASCADE"), index=True
    )
    # "question" or "answer", so you can show it on either side
    side: Mapped[str] = mapped_column(String(10), default="question")
    content_type: Mapped[str] = mapped_column(String(50))  # image/png, etc.
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)

class UserAvatar(Base):
    __tablename__ = "user_avatars"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("user_profiles.user_id", ondelete="CASCADE"),
        primary_key=True,
    )

    content_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    data: Mapped[bytes] = mapped_column(
        LargeBinary, nullable=False
    )
