"""Community actions persist once per user and never expose private decks or emails."""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.test_auth import client, engine, signup  # noqa: F401
from recall_db.models import Deck, DeckComment, DeckUpvote, Flashcard

OWNER = {"email": "student@example.com", "password": "study-password"}
OTHER = {"email": "other@example.com", "password": "study-password"}


def public_deck(client, title="Biology"):
    deck = client.post("/api/decks", json={"title": title}).json()
    assert client.put(f"/api/decks/{deck['id']}", json={
        "title": title, "version": 1, "flashcards": [{"question": "Q?", "answer": "A"}],
    }).status_code == 200
    assert client.put(f"/api/decks/{deck['id']}/sharing", json={"is_public": True}).status_code == 200
    return deck["id"]


def switch(client, credentials):
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json=credentials).status_code == 200


def test_votes_are_persistent_idempotent_and_independent(client):
    signup(client)
    deck = public_deck(client)
    path = f"/api/decks/{deck}"
    first = client.put(path + "/upvote").json()
    assert first["upvoted"] and first["upvote_count"] == 1
    assert client.put(path + "/upvote").json()["upvote_count"] == 1
    client.post("/api/auth/logout")
    signup(client, OTHER)
    assert not client.get(path + "/community").json()["upvoted"]
    assert client.put(path + "/upvote").json()["upvote_count"] == 2
    assert client.delete(path + "/upvote").json()["upvote_count"] == 1
    assert client.delete(path + "/upvote").json()["upvote_count"] == 1
    switch(client, OWNER)
    assert client.get(path + "/community").json()["upvoted"]


def test_comments_use_profiles_and_only_author_or_owner_can_delete(client):
    signup(client)
    deck = public_deck(client)
    path = f"/api/decks/{deck}/comments"
    client.post("/api/auth/logout")
    signup(client, OTHER)
    profile = client.patch("/api/me/profile", json={"username": "studybuddy", "display_name": "Study Buddy"})
    assert profile.status_code == 200
    comment = client.post(path, json={"body": "  Is card 1 correct?  "})
    assert comment.status_code == 201
    data = comment.json()
    assert data["body"] == "Is card 1 correct?" and data["username"] == "studybuddy"
    assert data["display_name"] == "Study Buddy" and data["can_delete"]
    assert OTHER["email"] not in comment.text
    client.post("/api/auth/logout")
    signup(client, {"email": "third@example.com", "password": "study-password"})
    assert not client.get(path).json()["comments"][0]["can_delete"]
    assert client.delete(f"{path}/{data['id']}").status_code == 403
    switch(client, OWNER)
    assert client.get(path).json()["comments"][0]["can_delete"]
    assert client.delete(f"{path}/{data['id']}").status_code == 204
    assert client.get(f"/api/decks/{deck}/community").json()["comment_count"] == 0


def test_author_can_delete_own_comment_and_wrong_deck_is_rejected(client):
    signup(client)
    first, second = public_deck(client), public_deck(client, "Chemistry")
    client.post("/api/auth/logout")
    signup(client, OTHER)
    comment = client.post(f"/api/decks/{first}/comments", json={"body": "Useful!"}).json()
    assert client.delete(f"/api/decks/{second}/comments/{comment['id']}").status_code == 404
    assert client.delete(f"/api/decks/{first}/comments/{comment['id']}").status_code == 204


@pytest.mark.parametrize("body", ["", "  \n ", "x" * 1001, None])
def test_invalid_comments_rejected(client, body):
    signup(client)
    deck = public_deck(client)
    assert client.post(f"/api/decks/{deck}/comments", json={"body": body}).status_code == 422
    assert client.get(f"/api/decks/{deck}/comments").json()["total"] == 0


def test_private_and_unpublished_decks_are_hidden_and_writes_need_auth(client):
    signup(client)
    deck = public_deck(client)
    path = f"/api/decks/{deck}"
    comment = client.post(path + "/comments", json={"body": "A correction"}).json()
    client.put(path + "/upvote")
    client.put(path + "/sharing", json={"is_public": False})
    assert client.get(path + "/comments").json()["total"] == 1
    assert client.post(path + "/comments", json={"body": "Closed"}).status_code == 409
    assert client.put(path + "/upvote").status_code == 409
    client.post("/api/auth/logout")
    for suffix in ["/comments", "/community"]:
        assert client.get(path + suffix).status_code == 401
    assert client.put(path + "/upvote").status_code == 401
    assert client.delete(path + "/upvote").status_code == 401
    assert client.post(path + "/comments", json={"body": "Hi"}).status_code == 401
    assert client.delete(path + f"/comments/{comment['id']}").status_code == 401
    signup(client, OTHER)
    for target in [deck, 999999]:
        hidden = f"/api/decks/{target}"
        assert client.get(hidden + "/community").status_code == 404
        assert client.get(hidden + "/comments").status_code == 404
        assert client.put(hidden + "/upvote").status_code == 404
        assert client.delete(hidden + "/upvote").status_code == 404
        assert client.post(hidden + "/comments", json={"body": "Hi"}).status_code == 404
        assert client.delete(hidden + f"/comments/{comment['id']}").status_code == 404


def test_sort_counts_search_and_comment_pagination(client):
    signup(client)
    first, second = public_deck(client, "Biology"), public_deck(client, "Genetics")
    client.put(f"/api/decks/{first}/upvote")
    for body in ["First", "Second", "Third"]:
        client.post(f"/api/decks/{first}/comments", json={"body": body})
    comments = client.get(f"/api/decks/{first}/comments?limit=2").json()
    assert [c["body"] for c in comments["comments"]] == ["Third", "Second"]
    assert comments["total"] == 3 and comments["has_more"]
    last = client.get(f"/api/decks/{first}/comments?limit=2&offset=2").json()
    assert last["comments"][0]["body"] == "First" and not last["has_more"]
    newest = client.get("/api/discover/decks").json()
    popular = client.get("/api/discover/decks?sort=upvotes").json()
    assert [d["id"] for d in newest] == [second, first]
    assert [d["id"] for d in popular] == [first, second]
    assert popular[0]["upvote_count"] == 1 and popular[0]["comment_count"] == 3
    assert popular[0]["card_count"] == 1  # joins must not multiply counts
    assert client.get("/api/discover/decks?sort=upvotes&q=genetics").json()[0]["id"] == second
    assert client.get("/api/discover/decks?sort=invalid").status_code == 422
    assert client.get(f"/api/decks/{first}/comments?limit=51").status_code == 422
    assert client.get(f"/api/decks/{first}/comments?offset=-1").status_code == 422
    client.put(f"/api/decks/{first}/sharing", json={"is_public": False})
    assert [d["id"] for d in client.get("/api/discover/decks?sort=upvotes").json()] == [second]


def test_deleting_deck_cascades_and_copies_start_without_votes_or_comments(client, engine):
    signup(client)
    deck = public_deck(client)
    client.put(f"/api/decks/{deck}/upvote")
    client.post(f"/api/decks/{deck}/comments", json={"body": "Great"})
    copied = client.post(f"/api/public/decks/{deck}/copy").json()["id"]
    summary = client.get(f"/api/decks/{copied}/community").json()
    assert summary["upvote_count"] == summary["comment_count"] == 0
    with Session(engine) as session:
        session.delete(session.get(Deck, deck)); session.commit()
        assert session.scalars(select(DeckComment)).all() == []
        assert session.scalars(select(DeckUpvote)).all() == []
