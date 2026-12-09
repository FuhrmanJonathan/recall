"""Upload notes -> extract text (if needed) -> OpenAI flashcards -> save as a Deck."""

import asyncio
import logging
import math
import os
import time
import uuid
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.deps import get_current_user, get_session
from app.documents import (
    PDF_MAGIC,
    SUPPORTED_EXTENSIONS,
    SourceKind,
    decode_text,
    detect_source_kind,
    extract_docx_text,
)
from app.quiz_questions import preserve_question
from app.autotag import TAG_MODES, auto_tag
from app.flashcards import (
    CardDraft,
    GenerationError,
    generate_cards_from_image,
    generate_cards_from_pdf,
    generate_cards_from_text,
    image_mime_type,
    normalize_focus,
)
from app.text import clean_text
from recall_db.models import COLORS, CardTag, Deck, DeckGroup, DeckLabel, DeckSource, Flashcard, LectureSource, NoteUpload, User

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)

# Both tag modes put tags on CARDS (app.autotag: clusters named by the LLM).
# "general" -> fewer, section-level tags; "specific" -> more, narrower concept tags.
_MAX_ITEMS = 10                               # labels per deck / tags per card

_SIZE_LIMITS = {
    SourceKind.TEXT: config.MAX_UPLOAD_BYTES,
    SourceKind.PDF: config.MAX_DOCUMENT_BYTES,
    SourceKind.DOCX: config.MAX_DOCUMENT_BYTES,
    SourceKind.IMAGE: config.MAX_IMAGE_BYTES,
}


def default_color(name: str) -> str:
    return COLORS[zlib.crc32(name.encode()) % len(COLORS)]


class ImageOut(BaseModel):
    """Image metadata only. The bytes are served by GET /api/images/{id}."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    side: str
    
class NamedOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    color: str

class NamedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    color: str = ""


class CardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    question: str
    answer: str
    needs_review: bool = False
    tags: list[NamedOut] = []
    images: list[ImageOut] = []

    @field_validator("tags")
    @classmethod
    def _sorted_tags(cls, v: list[NamedOut]) -> list[NamedOut]:
        return sorted(v, key=lambda t: t.name)


class DeckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    version: int = 1
    labels: list[NamedOut] = []
    flashcards: list[CardOut]


class GeneratedDeckOut(DeckOut):
    source: str  # "pdf", "text", "docx" or "image"
    added_count: int = 0
    skipped_count: int = 0


def _deck_out(deck: Deck) -> DeckOut:
    return DeckOut(
        id=deck.id, title=deck.title, version=deck.version,
        labels=[NamedOut.model_validate(l) for l in sorted(deck.labels, key=lambda l: l.name)],
        flashcards=[CardOut.model_validate(c) for c in sorted(deck.flashcards, key=lambda c: c.id)],
    )


def clean_items(raw: list[NamedIn], limit: int, known: dict[str, str]) -> dict[str, str]:
    """Normalize names to {name: color}. A color already stored for the name always wins."""
    out: dict[str, str] = {}
    for item in raw:
        name = " ".join(item.name.lower().split())
        if not name:
            continue
        if len(name) > 40:
            raise HTTPException(422, "Labels and tags can be up to 40 characters.")
        color = known.get(name) or (item.color if item.color in COLORS else default_color(name))
        out.setdefault(name, color)
    if len(out) > limit:
        raise HTTPException(422, f"Use up to {limit} per deck or card.")
    return out


def sync_items(rel: list, model: type, items: dict[str, str]) -> None:
    """Remove rows that are gone and add new ones. Existing rows keep their color."""
    for row in list(rel):
        if row.name not in items:
            rel.remove(row)
    have = {row.name for row in rel}
    for name, color in items.items():
        if name not in have:
            rel.append(model(name=name, color=color))


def known_label_colors(session: Session, user_id: int) -> dict[str, str]:
    """One color per label name across all of this user's decks."""
    rows = session.execute(
        select(DeckLabel.name, func.min(DeckLabel.color))
        .join(Deck, Deck.id == DeckLabel.deck_id)
        .where(Deck.user_id == user_id)
        .group_by(DeckLabel.name)
    ).all()
    return {name: color for name, color in rows}


@router.get("/flashcards/status")
def generation_status(user: User = Depends(get_current_user)) -> dict[str, bool]:
    """Read configuration only; never validate credentials with a paid request."""
    configured = bool(os.getenv("OPENAI_API_KEY", "").strip())
    # Photos are read by the same chat model as everything else, so they work whenever
    # generation does. The key is kept for older frontends.
    return {"configured": configured, "images_available": configured}


@dataclass
class _Upload:
    kind: SourceKind
    filename: str
    data: bytes
    text: str | None
    mode: str | None


async def _read_upload(
    file: UploadFile, tag_mode: str | None, deck_id: int | None, group_id: int | None,
    session: Session, user: User,
) -> _Upload:
    """Validate the request and read the file. Fast checks only; no AI calls."""
    if deck_id is not None and group_id is not None:
        raise HTTPException(422, "Choose an existing deck or a group for a new deck.")
    if group_id is not None:
        if session.scalar(select(DeckGroup.id).where(DeckGroup.id == group_id, DeckGroup.user_id == user.id)) is None:
            raise HTTPException(404, "Group not found.")
        session.rollback()
    if deck_id is not None:
        if session.scalar(select(Deck.id).where(Deck.id == deck_id, Deck.user_id == user.id)) is None:
            raise HTTPException(404, "Deck not found.")
        # Do not hold a read transaction open during a potentially long AI request.
        session.rollback()
    filename = file.filename or ""
    kind = detect_source_kind(filename)
    if kind is None:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type. Supported: {', '.join(SUPPORTED_EXTENSIONS)}",
        )

    mode = (tag_mode or "").strip().lower() or None
    if mode is not None and mode not in TAG_MODES:
        raise HTTPException(status_code=422, detail="tag_mode must be 'general' or 'specific'.")

    limit = _SIZE_LIMITS[kind]
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            status_code=413, detail=f"File is too large (max {limit // 1_000_000} MB)."
        )
    try:
        text = await _notes_text(kind, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _Upload(kind, filename, data, text, mode)


async def _build_deck(
    session: Session, user: User, upload: _Upload, *, title: str | None, focus: str | None,
    deck_id: int | None, group_id: int | None,
    progress: Callable[[str], None] = lambda stage: None,
) -> GeneratedDeckOut:
    """Generate cards (slow: AI), tag them, save the deck, and keep the notes file."""
    kind, filename, data, text, mode = (
        upload.kind, upload.filename, upload.data, upload.text, upload.mode
    )
    progress("generating")
    try:
        cards = await _make_cards(kind, filename, data, normalize_focus(focus), text=text)
    except GenerationError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not cards:
        raise HTTPException(status_code=422, detail="No flashcards could be generated.")

    deck_title = (title or PurePath(filename).stem or "Untitled deck").strip()[:200]
    # Tagging runs after generation: cluster the cards, then name the clusters.
    tags = None
    if mode:
        progress("tagging")
        tags = await auto_tag(cards, mode, subject=deck_title)

    progress("saving")
    source = _deck_source(kind, filename, data, text)
    # Keep the original upload in Saved notes too; it is committed with the deck.
    session.add(NoteUpload(
        user_id=user.id, title=deck_title,
        filename=PurePath(filename).name[:255] or "notes", data=data,
    ))
    if deck_id is None:
        deck = await run_in_threadpool(
            _save_deck, session, user, deck_title, cards, mode, tags, source, group_id
        )
        added, skipped = len(deck.flashcards), 0
    else:
        deck, added, skipped = await run_in_threadpool(
            _append_to_deck, session, user, deck_id, cards, mode, tags, source
        )
    return GeneratedDeckOut(**_deck_out(deck).model_dump(), source=kind.value,
                            added_count=added, skipped_count=skipped)


@router.post("/flashcards/generate", status_code=201)
async def generate_flashcards(
    file: UploadFile,
    title: str | None = Form(default=None),
    focus: str | None = Form(default=None, max_length=config.MAX_FOCUS_CHARS),
    tag_mode: str | None = Form(default=None),
    deck_id: int | None = Form(default=None, gt=0),
    group_id: int | None = Form(default=None, gt=0),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> GeneratedDeckOut:
    """Turn an uploaded file of class notes into a saved deck of flashcards.

    ``focus`` is optional free text (e.g. "DNA replication") telling the generator which
    topic to put extra emphasis on. ``tag_mode`` is optional too: ``"general"`` tags each
    card with 1-2 section-level topics (about one tag per 10 cards), ``"specific"`` with
    1-3 narrower concepts (about one tag per 5 cards). Either way a tag covers at least
    3-4 cards once the deck is big enough. Leave it out for no tags.
    """
    upload = await _read_upload(file, tag_mode, deck_id, group_id, session, user)
    return await _build_deck(session, user, upload, title=title, focus=focus,
                             deck_id=deck_id, group_id=group_id)


# --- Background generation jobs ------------------------------------------------------
# Generation can take longer than the frontend proxy allows for one request, so the web app
# starts a job and polls it. Jobs live in this process's memory for an hour.

_JOB_TTL_SECONDS = 3600


@dataclass
class _Job:
    user_id: int
    estimate_seconds: int
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started: float = field(default_factory=time.monotonic)
    finished: float | None = None
    status: str = "running"  # running | done | failed
    stage: str = "reading"   # reading | generating | tagging | saving
    result: dict | None = None
    error: str | None = None
    error_status: int | None = None


_JOBS: dict[str, _Job] = {}
_TASKS: set[asyncio.Task] = set()


def _estimate_seconds(upload: _Upload) -> int:
    """A rough guess for the progress bar; the UI copes when it runs over."""
    if upload.text is not None:
        chunks = max(1, math.ceil(len(upload.text) / config.GENERATION_CHUNK_CHARS))
        waves = math.ceil(chunks / max(1, config.MAX_CONCURRENT_REQUESTS))
        seconds = 20 + 25 * waves
    elif upload.kind is SourceKind.PDF:
        seconds = min(240, 35 + 12 * len(upload.data) // 1_000_000)
    else:
        seconds = 30
    if upload.mode:
        seconds += 25
    return seconds + 5


def _job_out(job: _Job) -> dict[str, Any]:
    end = job.finished if job.finished is not None else time.monotonic()
    return {
        "id": job.id, "status": job.status, "stage": job.stage,
        "elapsed_seconds": round(end - job.started, 1),
        "estimate_seconds": job.estimate_seconds,
        "result": job.result, "error": job.error, "error_status": job.error_status,
    }


def _prune_jobs() -> None:
    cutoff = time.monotonic() - _JOB_TTL_SECONDS
    for job_id in [j.id for j in _JOBS.values() if j.finished is not None and j.finished < cutoff]:
        _JOBS.pop(job_id, None)


async def _run_job(job: _Job, factory: sessionmaker, upload: _Upload, **options: Any) -> None:
    def progress(stage: str) -> None:
        job.stage = stage

    try:
        with factory() as session:
            user = session.get(User, job.user_id)
            if user is None:
                raise HTTPException(401, "Please log in.")
            result = await _build_deck(session, user, upload, progress=progress, **options)
        job.result = result.model_dump(mode="json")
        job.status = "done"
    except HTTPException as exc:
        job.status, job.error, job.error_status = "failed", str(exc.detail), exc.status_code
    except Exception:
        logger.exception("Flashcard generation job %s failed", job.id)
        job.status, job.error, job.error_status = "failed", "Could not generate cards right now.", 500
    finally:
        job.finished = time.monotonic()


@router.post("/flashcards/generate/jobs", status_code=202)
async def start_generation_job(
    file: UploadFile,
    title: str | None = Form(default=None),
    focus: str | None = Form(default=None, max_length=config.MAX_FOCUS_CHARS),
    tag_mode: str | None = Form(default=None),
    deck_id: int | None = Form(default=None, gt=0),
    group_id: int | None = Form(default=None, gt=0),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Same inputs as POST /flashcards/generate, but returns a job to poll right away."""
    upload = await _read_upload(file, tag_mode, deck_id, group_id, session, user)
    _prune_jobs()
    job = _Job(user_id=user.id, estimate_seconds=_estimate_seconds(upload))
    _JOBS[job.id] = job
    factory = sessionmaker(bind=session.get_bind(), autoflush=False, expire_on_commit=False)
    task = asyncio.create_task(_run_job(
        job, factory, upload, title=title, focus=focus, deck_id=deck_id, group_id=group_id,
    ))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return _job_out(job)


@router.get("/flashcards/generate/jobs/{job_id}")
def get_generation_job(job_id: str, user: User = Depends(get_current_user)) -> dict[str, Any]:
    job = _JOBS.get(job_id)
    if job is None or job.user_id != user.id:
        raise HTTPException(404, "This generation job is no longer available. Check My Decks.")
    return _job_out(job)


@router.get("/decks/{deck_id}")
def get_deck(
    deck_id: int,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> DeckOut:
    deck = session.get(Deck, deck_id)
    if deck is None or deck.user_id != user.id:
        raise HTTPException(status_code=404, detail="Deck not found.")
    return _deck_out(deck)


@router.delete("/decks/{deck_id}", status_code=204)
def delete_deck(
    deck_id: int,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Response:
    """Delete a deck with all of its cards, tags, images, reviews and saved notes."""
    deck = session.scalar(select(Deck).where(Deck.id == deck_id, Deck.user_id == user.id))
    if deck is None:
        raise HTTPException(status_code=404, detail="Deck not found.")
    session.delete(deck)  # cards cascade in the ORM; reviews etc. cascade in the database
    session.commit()
    return Response(status_code=204)


class DeckCardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int | None = Field(default=None, gt=0)
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)]
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5_000)]
    needs_review: bool = False
    tags: list[NamedIn] = Field(default_factory=list, max_length=_MAX_ITEMS)
    # The editor echoes each card's images back. Accept and ignore them, so a save can
    # never add, change, or delete an image (those use /api/cards/{id}/images).
    images: list[Any] = Field(default_factory=list, exclude=True)


class DeckUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    version: int = Field(ge=1)
    labels: list[NamedIn] = Field(default_factory=list, max_length=_MAX_ITEMS)
    flashcards: list[DeckCardIn] = Field(max_length=1000)


@router.put("/decks/{deck_id}")
def update_deck(
    deck_id: int,
    body: DeckUpdate,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> DeckOut:
    """Save an entire edit in one transaction, preserving retained cards' study history."""
    deck = session.scalar(select(Deck).where(Deck.id == deck_id, Deck.user_id == user.id))
    if deck is None:
        raise HTTPException(404, "Deck not found.")
    if deck.version != body.version:
        raise HTTPException(409, "This deck changed in another tab. Your edits have not been saved. Copy anything you need, then reload the latest deck.")
    existing = {card.id: card for card in deck.flashcards}
    ids = [card.id for card in body.flashcards if card.id is not None]
    if len(ids) != len(set(ids)) or any(card_id not in existing for card_id in ids):
        raise HTTPException(422, "Cards must belong to this deck and appear only once. Reload the deck and try again.")

    # Validate labels and tags BEFORE touching anything. Tag colors are scoped to this deck:
    # a name already used in this deck keeps its color, and later cards in this save agree.
    label_items = clean_items(body.labels, _MAX_ITEMS, known_label_colors(session, user.id))
    tag_colors = {t.name: t.color for c in deck.flashcards for t in c.tags}
    tag_items: list[dict[str, str]] = []
    for draft in body.flashcards:
        items = clean_items(draft.tags, _MAX_ITEMS, tag_colors)
        for name, color in items.items():
            tag_colors.setdefault(name, color)
        tag_items.append(items)

    # Claim this revision before editing cards, so a stale tab cannot delete newer work.
    claimed = session.execute(update(Deck).where(
        Deck.id == deck_id, Deck.user_id == user.id, Deck.version == body.version,
    ).values(title=body.title, version=Deck.version + 1).execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        session.rollback()
        raise HTTPException(409, "This deck changed in another tab. Your edits have not been saved. Copy anything you need, then reload the latest deck.")
    # Deletions cascade to tags, images, and reviews.
    kept = set(ids)
    for card_id, card in existing.items():
        if card_id not in kept:
            session.delete(card)
    sync_items(deck.labels, DeckLabel, label_items)
    for draft, items in zip(body.flashcards, tag_items):
        if draft.id is None:
            session.add(Flashcard(
                deck_id=deck.id, question=draft.question, answer=draft.answer,
                needs_review=draft.needs_review,
                tags=[CardTag(name=n, color=c) for n, c in items.items()],
            ))
        else:
            card = existing[draft.id]
            preserve_question(card)
            card.question = draft.question
            card.answer = draft.answer
            card.needs_review = draft.needs_review
            _drop_stale_blank(card)
            sync_items(card.tags, CardTag, items)
    session.commit()
    session.expire(deck)
    return _deck_out(deck)


class CardUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)] | None = None
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5_000)] | None = None
    needs_review: bool | None = None


@router.patch("/flashcards/{card_id}")
def update_flashcard(
    card_id: int,
    body: CardUpdate,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> CardOut:
    """Edit a card's text and/or its "needs review" flag.

    Editing the question or answer clears the flag unless ``needs_review`` is sent too.
    """
    card = session.scalar(
        select(Flashcard).join(Deck).where(Flashcard.id == card_id, Deck.user_id == user.id)
    )
    if card is None:
        raise HTTPException(status_code=404, detail="Flashcard not found.")

    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Nothing to update.")

    # Single-card edits must also invalidate open whole-deck editors.
    session.execute(update(Deck).where(Deck.id == card.deck_id).values(version=Deck.version + 1))
    preserve_question(card)
    if "question" in changes:
        card.question = changes["question"]
    if "answer" in changes:
        card.answer = changes["answer"]
        _drop_stale_blank(card)
    if "needs_review" in changes:
        card.needs_review = changes["needs_review"]
    elif "question" in changes or "answer" in changes:
        card.needs_review = False
    session.commit()
    return CardOut.model_validate(card)


def _drop_stale_blank(card: Flashcard) -> None:
    """An edited answer that no longer contains the stored quiz blank can't use it."""
    if card.cloze_blank and card.cloze_blank not in card.answer:
        card.cloze_blank = None


async def _notes_text(kind: SourceKind, data: bytes) -> str | None:
    """Cleaned text of .txt/.md/.docx notes; None for PDFs and photos (OpenAI reads those)."""
    if kind is SourceKind.TEXT:
        raw = decode_text(data)
    elif kind is SourceKind.DOCX:
        raw = await run_in_threadpool(extract_docx_text, data)
    else:
        return None

    text = clean_text(raw)  # same cleanup the /api/text endpoints use
    if not text:
        raise ValueError("Text is empty.")
    if len(text) > config.MAX_TEXT_CHARS:
        raise ValueError(f"Text is too long (max {config.MAX_TEXT_CHARS} characters).")
    return text


async def _make_cards(
    kind: SourceKind, filename: str, data: bytes, focus: str | None = None,
    *, text: str | None = None,
) -> list[CardDraft]:
    # PDFs and photos of written notes go straight to OpenAI, which reads them itself.
    if kind is SourceKind.PDF:
        if not data.startswith(PDF_MAGIC):
            raise ValueError("This file is not a valid PDF.")
        return await generate_cards_from_pdf(data, filename, focus=focus)
    if kind is SourceKind.IMAGE:
        return await generate_cards_from_image(data, focus=focus)

    # Other readable documents -> plain text -> OpenAI.
    if text is None:
        text = await _notes_text(kind, data)
    return await generate_cards_from_text(text, focus=focus)


def _deck_source(kind: SourceKind, filename: str, data: bytes, text: str | None) -> DeckSource:
    """What to keep of the upload so each card can point back into the notes."""
    source = DeckSource(kind=kind.value, filename=PurePath(filename).name[:255])
    if text is not None:
        source.text = text
    elif kind is SourceKind.PDF:
        source.content_type, source.data = "application/pdf", data
    elif kind is SourceKind.IMAGE:
        source.content_type, source.data = image_mime_type(data), data
    return source


def _save_deck(
    session: Session, user: User, title: str, cards: list[CardDraft],
    tag_mode: str | None = None, tags: list[list[str]] | None = None,
    source: DeckSource | None = None, group_id: int | None = None,
) -> Deck:
    if group_id is not None and session.scalar(select(DeckGroup.id).where(
        DeckGroup.id == group_id, DeckGroup.user_id == user.id,
    )) is None:
        raise HTTPException(404, "Group no longer available. No deck was created.")
    deck = Deck(title=title, user_id=user.id, group_id=group_id)
    if source is not None:
        deck.source = source
    _add_cards(session, user, deck, cards, tag_mode, tags)
    session.commit()
    return deck


def _append_to_deck(
    session: Session, user: User, deck_id: int, cards: list[CardDraft],
    tag_mode: str | None, tags: list[list[str]] | None, source: DeckSource,
) -> tuple[Deck, int, int]:
    claimed = session.execute(update(Deck).where(
        Deck.id == deck_id, Deck.user_id == user.id,
    ).values(version=Deck.version + 1).execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        session.rollback()
        raise HTTPException(404, "Deck no longer available. Your upload has not changed any cards.")
    deck = session.get(Deck, deck_id, populate_existing=True)
    seen = {" ".join(card.question.casefold().split()) for card in deck.flashcards}
    additions, added_tags = [], []
    for index, card in enumerate(cards):
        key = " ".join(card.question.casefold().split())
        if key not in seen:
            seen.add(key)
            additions.append(card)
            added_tags.append(tags[index] if tags is not None and len(tags) == len(cards) else [])
    if not additions:
        session.rollback()
        return deck, 0, len(cards)
    if len(deck.flashcards) + len(additions) > 1000:
        session.rollback()
        raise HTTPException(422, "This upload would exceed 1,000 cards in this deck. Use a smaller upload or create a new deck.")
    lecture = LectureSource(deck_id=deck.id, kind=source.kind, filename=source.filename,
                            text=source.text, content_type=source.content_type, data=source.data)
    session.add(lecture)
    session.flush()
    _add_cards(session, user, deck, additions, tag_mode, added_tags, lecture.id)
    session.commit()
    return deck, len(additions), len(cards) - len(additions)


def _add_cards(
    session: Session, user: User, deck: Deck, cards: list[CardDraft],
    tag_mode: str | None, tags: list[list[str]] | None, lecture_source_id: int | None = None,
) -> None:
    flashcards = [
        Flashcard(
            question=card.question, answer=card.answer,
            needs_review=card.needs_review, cloze_blank=card.cloze_blank or None,
            source_excerpt=card.source_quote or None, source_page=card.source_page or None,
            lecture_source_id=lecture_source_id,
        )
        for card in cards
    ]
    for flashcard in flashcards:
        preserve_question(flashcard)

    names = tags if tags is not None and len(tags) == len(cards) else [[] for _ in cards]
    if tag_mode in TAG_MODES:
        # Auto-tags are CARD tags, scoped to this deck (shown in Study and the editor).
        # They never become deck labels: a label on the deck applies to every card.
        colors = {t.name: t.color for c in deck.flashcards for t in c.tags}
        for flashcard, ns in zip(flashcards, names):
            unique = list(dict.fromkeys(ns))[:_MAX_ITEMS]
            flashcard.tags = [CardTag(name=n, color=colors.get(n) or default_color(n)) for n in unique]

    deck.flashcards.extend(flashcards)
    session.add(deck)
