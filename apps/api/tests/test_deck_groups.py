"""Groups stay private, and moving decks leaves study data intact."""
from tests.test_auth import client, engine, signup  # noqa: F401


def test_groups_persist_and_move_decks_without_changing_cards(client):
    assert client.get("/api/deck-groups").status_code == 401
    assert client.post("/api/deck-groups", json={"name":"Biology"}).status_code == 401
    signup(client)
    deck_id = client.post("/api/decks", json={"title":"Lecture 1"}).json()["id"]
    before = client.get(f"/api/decks/{deck_id}").json()
    group = client.post("/api/deck-groups", json={"name":" Biology "})
    assert group.status_code == 201
    group_id = group.json()["id"]
    assert client.get("/api/deck-groups").json() == [{"id":group_id,"name":"Biology"}]
    assert client.post("/api/deck-groups", json={"name":"Biology"}).status_code == 409
    assert client.post("/api/deck-groups", json={"name":" "}).status_code == 422
    assert client.patch(f"/api/decks/{deck_id}/group", json={"group_id":group_id}).status_code == 200
    assert client.get("/api/decks").json()[0]["group_id"] == group_id
    assert client.get(f"/api/decks/{deck_id}").json() == before
    assert client.patch(f"/api/decks/{deck_id}/group", json={"group_id":None}).status_code == 200
    assert client.get("/api/decks").json()[0]["group_id"] is None


def test_cannot_use_someone_elses_group_or_deck(client):
    signup(client)
    original = client.post("/api/decks", json={"title":"Private"}).json()["id"]
    group = client.post("/api/deck-groups", json={"name":"Private"}).json()["id"]
    client.post("/api/auth/logout")
    signup(client, {"email":"other@example.com","password":"study-password"})
    own = client.post("/api/decks", json={"title":"Mine"}).json()["id"]
    assert client.get("/api/deck-groups").json() == []
    assert client.patch(f"/api/decks/{own}/group", json={"group_id":group}).status_code == 404
    assert client.patch(f"/api/decks/{original}/group", json={"group_id":None}).status_code == 404
    assert client.get("/api/decks").json()[0]["group_id"] is None


def test_create_deck_directly_in_group(client, monkeypatch):
    from app import generate
    from app.flashcards import CardDraft
    signup(client)
    group_id = client.post("/api/deck-groups", json={"name":"Biology"}).json()["id"]
    manual = client.post("/api/decks", json={"title":"Lecture 1", "group_id":group_id})
    assert manual.status_code == 201
    assert manual.json()["group_id"] == group_id
    async def cards(*args, **kwargs):
        return [CardDraft(question="What is DNA?", answer="Genetic material")]
    monkeypatch.setattr(generate, "generate_cards_from_text", cards)
    generated = client.post("/api/flashcards/generate", data={"group_id":group_id}, files={"file":("Lecture2.txt",b"DNA")})
    assert generated.status_code == 201, generated.text
    assert len(client.get("/api/decks").json()) == 2
    assert all(deck["group_id"] == group_id for deck in client.get("/api/decks").json())
    client.post("/api/auth/logout")
    signup(client, {"email":"other@example.com","password":"study-password"})
    async def unexpected(*args, **kwargs):
        raise AssertionError("Foreign groups must be rejected before AI generation")
    monkeypatch.setattr(generate, "generate_cards_from_text", unexpected)
    assert client.post("/api/decks", json={"title":"No", "group_id":group_id}).status_code == 404
    assert client.post("/api/flashcards/generate", data={"group_id":group_id}, files={"file":("notes.txt",b"Notes")}).status_code == 404
    assert client.get("/api/decks").json() == []
