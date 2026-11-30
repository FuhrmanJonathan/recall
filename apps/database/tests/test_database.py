import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from recall_db.database import Base, create_database_engine, create_tables
from recall_db.models import AuthSession, Deck, DeckGroup, Flashcard, GoogleIdentity, GoogleLoginChallenge, User


@pytest.fixture()
def session(tmp_path):
    database_path = tmp_path / "test.db"
    engine = create_database_engine(f"sqlite:///{database_path}")
    Base.metadata.create_all(engine)

    with Session(engine) as database_session:
        yield database_session

    engine.dispose()


def test_user_deck_and_flashcard_relationships(session: Session):
    user = User(email="student@example.com", password_hash="hashed-password")
    deck = Deck(title="CS 370", owner=user)
    deck.flashcards.append(
        Flashcard(question="What is Scrum?", answer="An agile framework.")
    )
    session.add(user)
    session.commit()

    stored_deck = session.scalar(select(Deck).where(Deck.title == "CS 370"))

    assert stored_deck is not None
    assert stored_deck.owner.email == "student@example.com"
    assert len(stored_deck.flashcards) == 1
    assert stored_deck.flashcards[0].question == "What is Scrum?"


def test_duplicate_email_is_rejected(session: Session):
    session.add(User(email="student@example.com", password_hash="first"))
    session.commit()
    session.add(User(email="student@example.com", password_hash="second"))

    with pytest.raises(IntegrityError):
        session.commit()


def test_google_tables_are_added_to_existing_database_without_changing_accounts(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'existing.db'}")
    Base.metadata.create_all(engine, tables=[User.__table__, DeckGroup.__table__, Deck.__table__])
    with Session(engine) as session:
        user = User(email="existing@example.com", password_hash="keep-this-hash")
        session.add(user)
        session.flush()
        session.add(Deck(user_id=user.id, title="Keep this deck"))
        session.commit()
        user_id = user.id
    create_tables(engine)
    create_tables(engine)  # Startup remains idempotent.
    with Session(engine) as session:
        assert session.get(User, user_id).password_hash == "keep-this-hash"
        assert session.scalar(select(Deck)).title == "Keep this deck"
        assert session.scalars(select(GoogleIdentity)).all() == []
        assert session.scalars(select(GoogleLoginChallenge)).all() == []
        session.add(GoogleIdentity(subject="google-subject", user_id=user_id))
        session.commit()
        session.delete(session.get(User, user_id))
        session.commit()
        assert session.scalars(select(GoogleIdentity)).all() == []
    engine.dispose()


def test_flashcard_requires_an_existing_deck(session: Session):
    session.add(
        Flashcard(deck_id=999, question="Orphan question", answer="Orphan answer")
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_deleting_user_cascades_to_decks_and_flashcards(session: Session):
    user = User(email="delete@example.com", password_hash="hashed-password")
    deck = Deck(title="Temporary", owner=user)
    deck.flashcards.append(Flashcard(question="Delete me?", answer="Yes."))
    session.add(user)
    session.commit()

    session.delete(user)
    session.commit()

    assert session.scalars(select(Deck)).all() == []
    assert session.scalars(select(Flashcard)).all() == []


def test_auth_session_requires_an_existing_user(session: Session):
    session.add(AuthSession(token_hash="a" * 64, user_id=999, expires_at=2_000_000_000))

    with pytest.raises(IntegrityError):
        session.commit()


def test_deleting_user_cascades_to_auth_sessions(session: Session):
    user = User(email="sessions@example.com", password_hash="hashed-password")
    user.sessions.append(AuthSession(token_hash="a" * 64, expires_at=2_000_000_000))
    session.add(user)
    session.commit()

    stored_session = session.get(AuthSession, "a" * 64)
    assert stored_session is not None
    assert stored_session.user.email == "sessions@example.com"

    session.delete(user)
    session.commit()

    assert session.scalars(select(AuthSession)).all() == []


def test_existing_decks_gain_revision_without_losing_data(tmp_path):
    from sqlalchemy import text
    from recall_db.database import create_tables

    engine = create_database_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE decks (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, title VARCHAR(200) NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL)"))
        connection.execute(text("INSERT INTO decks (id, user_id, title) VALUES (1, 1, 'Existing deck')"))
    create_tables(engine)
    create_tables(engine)  # Repeated startup must be safe.
    with engine.connect() as connection:
        assert connection.execute(text("SELECT title, version, is_public, description, subject FROM decks WHERE id=1")).one() == ('Existing deck', 1, 0, '', '')
        assert connection.execute(text("SELECT group_id FROM decks WHERE id=1")).scalar() is None
    engine.dispose()
