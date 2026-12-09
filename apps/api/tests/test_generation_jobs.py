import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import generate, main
from app.deps import get_session
from app.flashcards import CardDraft, GenerationError
from app.main import app
from recall_db.database import Base, create_database_engine, create_tables
from recall_db.models import Deck, NoteUpload

CARDS = [
    CardDraft(question="What is mitosis?", answer="Cell division."),
    CardDraft(question="What is the powerhouse of the cell?", answer="The mitochondria."),
]


@pytest.fixture()
def engine(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def _signup(client, email):
    response = client.post("/api/auth/signup", json={"email": email, "password": "study-password"})
    assert response.status_code == 201


@pytest.fixture()
def client(engine, monkeypatch):
    def override_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    monkeypatch.setattr(main, "create_tables", lambda: create_tables(engine))
    try:
        with TestClient(app) as client:
            _signup(client, "student@example.com")
            yield client
    finally:
        app.dependency_overrides.clear()


def _wait(client, job_id):
    for _ in range(200):
        body = client.get(f"/api/flashcards/generate/jobs/{job_id}").json()
        if body["status"] != "running":
            return body
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_job_generates_deck_and_saves_notes(client, engine, monkeypatch):
    async def fake_text(text, *, focus=None):
        return CARDS

    monkeypatch.setattr(generate, "generate_cards_from_text", fake_text)
    response = client.post(
        "/api/flashcards/generate/jobs", data={"title": "Bio"},
        files={"file": ("bio.txt", b"Mitosis is cell division.", "text/plain")},
    )
    assert response.status_code == 202
    started = response.json()
    assert started["status"] == "running"
    assert started["estimate_seconds"] > 0

    done = _wait(client, started["id"])
    assert done["status"] == "done"
    assert done["result"]["title"] == "Bio"
    assert len(done["result"]["flashcards"]) == 2

    with Session(engine) as session:
        assert session.scalar(select(Deck)).title == "Bio"
        note = session.scalar(select(NoteUpload))
        assert (note.title, note.filename, note.data) == ("Bio", "bio.txt", b"Mitosis is cell division.")
    assert [n["title"] for n in client.get("/api/notes").json()] == ["Bio"]


def test_job_reports_generation_failure(client, engine, monkeypatch):
    async def failing(text, *, focus=None):
        raise GenerationError("OpenAI request failed: boom")

    monkeypatch.setattr(generate, "generate_cards_from_text", failing)
    started = client.post(
        "/api/flashcards/generate/jobs",
        files={"file": ("bio.txt", b"Mitosis", "text/plain")},
    ).json()
    done = _wait(client, started["id"])
    assert done["status"] == "failed"
    assert done["error_status"] == 502
    with Session(engine) as session:
        assert session.scalar(select(Deck)) is None
        assert session.scalar(select(NoteUpload)) is None


def test_job_validates_before_starting(client):
    response = client.post(
        "/api/flashcards/generate/jobs", files={"file": ("virus.exe", b"x", "application/octet-stream")},
    )
    assert response.status_code == 415


def test_job_is_private_to_its_owner(client, monkeypatch):
    async def fake_text(text, *, focus=None):
        return CARDS

    monkeypatch.setattr(generate, "generate_cards_from_text", fake_text)
    job_id = client.post(
        "/api/flashcards/generate/jobs", files={"file": ("bio.txt", b"Mitosis", "text/plain")},
    ).json()["id"]
    _wait(client, job_id)
    client.post("/api/auth/logout")
    _signup(client, "other@example.com")
    assert client.get(f"/api/flashcards/generate/jobs/{job_id}").status_code == 404
