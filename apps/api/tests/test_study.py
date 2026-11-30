"""Study queues and labels use isolated databasess"""

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import reviews
from app.security import COOKIE_NAME
from recall_db.database import Base, create_database_engine, create_tables
from recall_db.models import CardLabel, CardReviewState, CardTag, Deck, Flashcard, Review, User
from tests.test_reviews import START, setup  # shared isolated client + authentication fixture


AUTH = {"cookie": f"{COOKIE_NAME}=owner-token"}
OTHER = {"cookie": f"{COOKIE_NAME}=other-token"}


def get(client, query="", headers=AUTH):
    return client.get(f"/api/study/cards{query}", headers=headers)


def put(client, card, labels, headers=AUTH):
    return client.put(f"/api/flashcards/{card}/labels", headers=headers, json={"labels": labels})


def populate(engine, owner, other):
    with Session(engine) as session:
        deck = Deck(title="Second deck", user_id=owner)
        foreign = Deck(title="Private", user_id=other)
        cards = [Flashcard(deck=deck, question=name, answer=name) for name in ["overdue", "boundary", "future"]]
        outsider = Flashcard(deck=foreign, question="Secret", answer="Secret")
        session.add_all([*cards, outsider]); session.flush()
        for card, delta in zip(cards, [-1, 0, 1]):
            session.add(CardReviewState(user_id=owner, flashcard_id=card.id,
                repetitions=1, interval_days=1, ease_factor=2.5,
                last_reviewed_at=START - timedelta(days=2), due_at=START + timedelta(seconds=delta)))
        session.add(CardTag(flashcard_id=outsider.id, name="private"))
        session.commit()
        return [card.id for card in cards], deck.id, outsider.id, foreign.id


def test_difficult_queue_requires_two_recent_ratings_from_this_user(setup):
    client, engine, (owner, other, _) = setup
    (overdue, boundary, future), _, outsider, _ = populate(engine, owner, other)
    with Session(engine) as session:
        for user, card, rating, age in [
            (owner, future, "Again", 1), (owner, future, "Hard", 2),
            (owner, overdue, "Hard", 1), (owner, overdue, "Again", 31),
            (owner, boundary, "Hard", 1), (other, boundary, "Again", 2),
            (owner, outsider, "Hard", 1), (owner, outsider, "Again", 2),
        ]:
            session.add(Review(user_id=user, flashcard_id=card, rating=rating,
                               created_at=START - timedelta(days=age)))
        session.commit()
    response = get(client, "?mode=difficult")
    assert response.status_code == 200, response.text
    assert [card["id"] for card in response.json()["cards"]] == [future]
    with Session(engine) as session:
        assert session.get(CardReviewState, (owner, future)).version == 1


def test_due_boundary_order_and_practice_are_read_only(setup):
    client, engine, (owner, other, new_card) = setup
    (overdue, boundary, future), _, _, _ = populate(engine, owner, other)
    due = get(client).json()
    assert due["total"] == 3
    assert [card["id"] for card in due["cards"]] == [overdue, boundary, new_card]
    assert [card["status"] for card in due["cards"]] == ["due", "due", "new"]
    assert due["cards"][0]["due_at"].endswith("Z")
    for _ in range(2):
        practice = get(client, "?mode=practice").json()
        assert [card["id"] for card in practice["cards"]] == [overdue, boundary, new_card, future]
        assert practice["cards"][-1]["status"] == "upcoming"
    with Session(engine) as session:
        assert session.scalars(select(Review)).all() == []
        assert len(session.scalars(select(CardReviewState)).all()) == 3
        state = session.get(CardReviewState, (owner, future))
        assert (state.repetitions, state.interval_days, state.ease_factor, state.version) == (1, 1, 2.5, 1)
        assert reviews._stored_utc(state.due_at) == START + timedelta(seconds=1)


def test_labels_normalize_persist_filter_and_clear(setup):
    client, engine, (_, _, card) = setup
    response = put(client, card, [" Biology ", "BIOLOGY", "Chapter   3", "Ｅｘａｍ １"])
    assert response.status_code == 200
    assert response.json() == {"labels": ["biology", "chapter 3", "exam 1"]}
    assert client.get("/api/labels", headers=AUTH).json() == ["biology", "chapter 3", "exam 1"]
    assert get(client, "?label=BIOLOGY").json()["cards"][0]["labels"] == response.json()["labels"]
    assert get(client, "?label=missing").json()["total"] == 0
    assert put(client, card, ["new label"]).status_code == 200
    assert get(client, "?label=biology").json()["cards"] == []
    assert put(client, card, []).status_code == 200
    assert client.get("/api/labels", headers=AUTH).json() == []
    with Session(engine) as session:
        assert session.scalars(select(CardTag)).all() == []


def test_auth_ownership_and_filters(setup):
    client, engine, (owner, other, card) = setup
    cards, deck, outsider, foreign_deck = populate(engine, owner, other)
    assert get(client, headers={}).status_code == 401
    assert client.get("/api/labels").status_code == 401
    assert put(client, card, ["test"], headers={}).status_code == 401
    assert put(client, card, ["test"], headers=OTHER).status_code == 404
    assert put(client, outsider, ["test"]).status_code == 404
    assert put(client, 999999, ["test"]).status_code == 404
    assert client.get("/api/labels", headers=AUTH).json() == []
    assert client.get("/api/labels", headers=OTHER).json() == ["private"]
    assert get(client, f"?deck_id={foreign_deck}").status_code == 404
    assert get(client, "?deck_id=999999").status_code == 404
    assert put(client, cards[0], ["biology"]).status_code == 200
    filtered = get(client, f"?deck_id={deck}&label=biology").json()
    assert [c["id"] for c in filtered["cards"]] == [cards[0]]
    assert get(client, "?label=private").json()["cards"] == []
    assert get(client, "?mode=practice", headers=OTHER).json()["total"] == 1


@pytest.mark.parametrize("labels", [[""], ["  "], ["a,b"], ["a" * 41], ["a"] * 11, [None], [3], "biology"])
def test_invalid_labels_leave_existing_labels_intact(setup, labels):
    client, _, (_, _, card) = setup
    assert put(client, card, ["keep"]).status_code == 200
    assert put(client, card, labels).status_code == 422
    assert client.get("/api/labels", headers=AUTH).json() == ["keep"]


@pytest.mark.parametrize("query", ["?mode=wrong", "?offset=-1", "?limit=101", "?limit=0", "?deck_id=0", "?label=%20"])
def test_invalid_queries(setup, query):
    client, _, _ = setup
    assert get(client, query).status_code == 422


def test_pagination_and_formal_review_removes_due_card(setup):
    client, engine, (owner, other, card) = setup
    populate(engine, owner, other)
    first = get(client, "?limit=2").json()
    second = get(client, "?limit=2&offset=2").json()
    assert first["total"] == second["total"] == 3
    assert len(first["cards"]) == 2 and len(second["cards"]) == 1
    assert {c["id"] for c in first["cards"]}.isdisjoint({c["id"] for c in second["cards"]})
    assert client.post("/api/reviews", headers=AUTH, json={"flashcard_id": card, "rating": "Good"}).status_code == 201
    assert card not in [c["id"] for c in get(client).json()["cards"]]
    assert card in [c["id"] for c in get(client, "?mode=practice").json()["cards"]]


def test_additive_schema_and_cascade(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'old.db'}")
    try:
        Base.metadata.create_all(engine, tables=[t for t in Base.metadata.sorted_tables if t.name != "card_labels"])
        with Session(engine) as session:
            user = User(email="existing@example.com", password_hash="placeholder")
            card = Flashcard(deck=Deck(owner=user, title="Existing"), question="Q", answer="A")
            session.add(card); session.commit(); card_id = card.id
        create_tables(engine); create_tables(engine)
        with Session(engine) as session:
            assert session.get(Flashcard, card_id).question == "Q"
            session.add(CardTag(flashcard_id=card_id, name="test")); session.commit()
            session.delete(session.get(Flashcard, card_id)); session.commit()
            assert session.scalars(select(CardTag)).all() == []
    finally:
        engine.dispose()


def test_legacy_study_labels_move_into_card_tags_once(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    try:
        create_tables(engine)
        with Session(engine) as session:
            user = User(email="legacy@example.com", password_hash="placeholder")
            card = Flashcard(deck=Deck(owner=user, title="Old"), question="Q", answer="A")
            session.add(card); session.flush()
            session.add_all([CardLabel(flashcard_id=card.id, name="exam", color="red"),
                             CardLabel(flashcard_id=card.id, name="biology"),
                             CardTag(flashcard_id=card.id, name="biology", color="green")])
            session.commit(); card_id = card.id
        create_tables(engine)
        with Session(engine) as session:
            assert session.scalars(select(CardLabel)).all() == []
            tags = {t.name: t.color for t in session.scalars(select(CardTag).where(CardTag.flashcard_id == card_id))}
            assert tags == {"biology": "green", "exam": "red"}
            session.delete(session.get(CardTag, (card_id, "exam"))); session.commit()
        create_tables(engine)  # a deleted tag never comes back
        with Session(engine) as session:
            assert [t.name for t in session.scalars(select(CardTag))] == ["biology"]
    finally:
        engine.dispose()


def test_study_label_edits_bump_the_deck_version(setup):
    client, engine, (_, _, card) = setup
    with Session(engine) as session:
        before = session.get(Flashcard, card).deck.version
    assert put(client, card, ["biology"]).status_code == 200
    with Session(engine) as session:
        assert session.get(Flashcard, card).deck.version == before + 1
        assert [t.name for t in session.get(Flashcard, card).tags] == ["biology"]


def test_multiple_decks_and_tags_use_union_within_groups_and_intersection_between(setup):
    client, engine, (owner, other, first_card) = setup
    (overdue, boundary, future), second_deck, _, _ = populate(engine, owner, other)
    with Session(engine) as session:
        first_deck = session.get(Flashcard, first_card).deck_id
        extra = Flashcard(deck=Deck(user_id=owner, title="Unselected"), question="Other", answer="A")
        session.add(extra)
        session.flush()
        for card, tags in [(first_card, ["midterm 2"]), (overdue, ["midterm 2", "biology"]),
                           (boundary, ["chapter 6"]), (future, ["midterm 2"]), (extra.id, ["midterm 2"])]:
            session.add_all([CardTag(flashcard_id=card, name=tag) for tag in tags])
        session.commit()
    params = [("deck_ids", first_deck), ("deck_ids", second_deck),
              ("labels", "MIDTERM 2"), ("labels", "chapter 6"), ("labels", "midterm 2")]
    result = client.get("/api/study/cards", headers=AUTH, params=params)
    assert result.status_code == 200
    assert result.json()["total"] == 3
    assert [c["id"] for c in result.json()["cards"]] == [overdue, boundary, first_card]
    # Two matching tags on one card still return one card and one count.
    dedup = get(client, "?labels=midterm%202&labels=biology").json()
    assert len({c["id"] for c in dedup["cards"]}) == dedup["total"] == 3
    practice = client.get("/api/study/cards", headers=AUTH, params=params + [("mode", "practice")]).json()
    assert practice["total"] == 4 and future in [c["id"] for c in practice["cards"]]
    with Session(engine) as session:
        assert session.scalars(select(Review)).all() == []


def test_multi_selection_ownership_empty_results_and_pagination(setup):
    client, engine, (owner, other, card) = setup
    (overdue, boundary, _), deck, _, foreign_deck = populate(engine, owner, other)
    assert get(client, f"?deck_ids={deck}&deck_ids={foreign_deck}").status_code == 404
    assert get(client, f"?deck_ids={deck}&deck_ids=999999").status_code == 404
    assert get(client, "?deck_ids=0").status_code == 422
    assert get(client, "?labels=%20").status_code == 422
    assert get(client, f"?deck_ids={deck}&labels=nonexistent").json()["total"] == 0
    first = get(client, f"?deck_ids={deck}&limit=1").json()
    second = get(client, f"?deck_ids={deck}&limit=1&offset=1").json()
    assert first["total"] == second["total"] == 2
    assert [c["id"] for c in first["cards"]] == [overdue]
    assert [c["id"] for c in second["cards"]] == [boundary]
    # Legacy links still filter correctly alongside the new query format.
    assert get(client, f"?deck_id={deck}").json()["total"] == 2


@pytest.mark.parametrize("query", ["&".join(["deck_ids=1"] * 51), "&".join(["labels=test"] * 31)])
def test_selection_limits(setup, query):
    client, _, _ = setup
    assert get(client, f"?{query}").status_code == 422
