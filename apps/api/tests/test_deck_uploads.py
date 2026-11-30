"""New lectures append without changing existing cards, history, or organization."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.test_auth import client, engine, signup  # noqa: F401
from app import generate
from app.flashcards import CardDraft, GenerationError
from recall_db.models import CardLabel, CardReviewState, Deck, DeckLabel, DeckSource, Flashcard, LectureSource, Review


def test_append_preserves_progress_and_invalidates_stale_editor(client, engine, monkeypatch):
    owner = signup(client).json()["id"]
    with Session(engine) as session:
        deck = Deck(user_id=owner, title="Biology", is_public=True, description="My notes")
        card = Flashcard(question="What is DNA?", answer="My edited answer", needs_review=True)
        deck.flashcards.append(card)
        session.add(deck); session.flush()
        deck_id, card_id = deck.id, card.id
        session.add_all([CardLabel(flashcard_id=card.id, name="original"),
                         Review(user_id=owner, flashcard_id=card.id, rating="Good"),
                         CardReviewState(user_id=owner, flashcard_id=card.id, repetitions=3, interval_days=8)])
        session.commit()
    old = client.get(f"/api/decks/{deck_id}").json()
    async def cards(*args, **kwargs):
        return [CardDraft(question=" what IS  dna? ", answer="Do not overwrite"),
                CardDraft(question="What is mitosis?", answer="Cell division", cloze_blank="division", source_quote="Cell division")]
    monkeypatch.setattr(generate, "generate_cards_from_text", cards)
    async def tags(cards, mode, **kwargs):
        return [["genetics"], ["cells"]]
    monkeypatch.setattr(generate, "auto_tag", tags)
    body = {"deck_id": deck_id, "title": "Must not rename", "tag_mode": "general"}
    upload = lambda: client.post("/api/flashcards/generate", data=body, files={"file": ("lecture2.txt", b"Cell division")})
    result = upload()
    assert result.status_code == 201, result.text
    data = result.json()
    assert (data["id"], data["title"], data["version"], data["added_count"], data["skipped_count"]) == (deck_id, "Biology", 2, 1, 1)
    assert data["flashcards"][0] == old["flashcards"][0]
    assert upload().json()["added_count"] == 0
    assert client.put(f"/api/decks/{deck_id}", json={k:v for k,v in old.items() if k != "id"}).status_code == 409
    with Session(engine) as session:
        assert len(session.scalars(select(Deck)).all()) == 1
        assert session.get(Deck, deck_id).is_public
        assert session.get(Deck, deck_id).description == "My notes"
        assert session.get(CardReviewState, (owner, card_id)).interval_days == 8
        assert len(session.scalars(select(Review)).all()) == 1
        assert session.get(CardLabel, (card_id, "original")) is not None
        new = session.get(Flashcard, data["flashcards"][1]["id"])
        assert new.quiz_question.answer == "division"
        assert "cells" in {tag.name for tag in new.tags}
        assert session.get(LectureSource, new.lecture_source_id).text == "Cell division"
    source = client.get(f"/api/flashcards/{new.id}/source").json()
    assert source["filename"] == "lecture2.txt" and source["context"]["match"] == "Cell division"


def test_target_ownership_checked_before_generation(client, engine, monkeypatch):
    user = signup(client).json()["id"]
    with Session(engine) as session:
        deck = Deck(user_id=user, title="Private")
        session.add(deck); session.commit(); deck_id = deck.id
    client.post("/api/auth/logout")
    signup(client, {"email":"other@example.com", "password":"study-password"})
    async def unexpected(*args, **kwargs):
        raise AssertionError("Must reject before a paid request")
    monkeypatch.setattr(generate, "generate_cards_from_text", unexpected)
    for target in [deck_id, 999999]:
        assert client.post("/api/flashcards/generate", data={"deck_id":target}, files={"file":("notes.txt", b"Notes")}).status_code == 404


def test_failed_generation_leaves_target_unchanged(client, monkeypatch):
    signup(client)
    deck_id = client.post("/api/decks", json={"title":"Biology"}).json()["id"]
    before = client.get(f"/api/decks/{deck_id}").json()
    async def failed(*args, **kwargs):
        raise GenerationError("Provider unavailable")
    monkeypatch.setattr(generate, "generate_cards_from_text", failed)
    assert client.post("/api/flashcards/generate", data={"deck_id":deck_id}, files={"file":("notes.txt",b"Notes")}).status_code == 502
    assert client.get(f"/api/decks/{deck_id}").json() == before


def test_append_limit_is_atomic(client, engine, monkeypatch):
    owner = signup(client).json()["id"]
    with Session(engine) as session:
        deck = Deck(user_id=owner, title="Full deck")
        deck.flashcards = [Flashcard(question=f"Q{i}", answer="A") for i in range(1000)]
        session.add(deck); session.commit(); deck_id = deck.id
    async def cards(*args, **kwargs):
        return [CardDraft(question="A new question", answer="A new answer")]
    monkeypatch.setattr(generate, "generate_cards_from_text", cards)
    response = client.post("/api/flashcards/generate", data={"deck_id":deck_id}, files={"file":("notes.txt",b"Notes")})
    assert response.status_code == 422
    with Session(engine) as session:
        deck = session.get(Deck, deck_id)
        assert deck.version == 1
        assert len(deck.flashcards) == 1000


def test_target_rechecked_after_generation(client, engine, monkeypatch):
    signup(client)
    deck_id = client.post("/api/decks", json={"title":"Temporary"}).json()["id"]
    async def cards(*args, **kwargs):
        with Session(engine) as session:
            session.delete(session.get(Deck, deck_id)); session.commit()
        return [CardDraft(question="New", answer="Answer")]
    monkeypatch.setattr(generate, "generate_cards_from_text", cards)
    response = client.post("/api/flashcards/generate", data={"deck_id":deck_id}, files={"file":("notes.txt",b"Notes")})
    assert response.status_code == 404
    with Session(engine) as session:
        assert session.scalars(select(Deck)).all() == []
        assert session.scalars(select(Flashcard)).all() == []


def test_current_card_tags_work_in_study_and_legacy_editor_stays_in_sync(client, engine):
    from recall_db.models import CardTag
    from tests.test_auth import signup
    owner = signup(client).json()["id"]
    with Session(engine) as session:
        deck = Deck(user_id=owner, title="New tags")
        card = Flashcard(question="Q", answer="A", tags=[CardTag(name="midterm", color="teal")])
        deck.flashcards.append(card)
        session.add(deck); session.commit()
        deck_id, card_id = deck.id, card.id
    assert "midterm" in client.get("/api/labels").json()
    queue = client.get("/api/study/cards?label=midterm").json()
    assert queue["total"] == 1 and queue["cards"][0]["labels"] == ["midterm"]
    old_deck = client.get(f"/api/decks/{deck_id}").json()
    assert client.put(f"/api/flashcards/{card_id}/labels", json={"labels": ["final"]}).status_code == 200
    assert client.get("/api/study/cards?label=midterm").json()["total"] == 0
    assert client.get("/api/study/cards?label=final").json()["total"] == 1
    current = client.get(f"/api/decks/{deck_id}").json()
    assert current["version"] > old_deck["version"]
    assert current["flashcards"][0]["tags"][0]["name"] == "final"
    current["flashcards"][0]["tags"] = [{"name": "updated", "color": "purple"}]
    assert client.put(f"/api/decks/{deck_id}", json={key: value for key, value in current.items() if key != "id"}).status_code == 200
    assert client.get("/api/study/cards?label=final").json()["total"] == 0
    assert client.get("/api/study/cards?label=updated").json()["total"] == 1
