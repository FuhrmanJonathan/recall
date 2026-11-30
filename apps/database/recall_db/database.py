import os
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker


DATABASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATABASE_URL = f"sqlite:///{DATABASE_DIR / 'recall.db'}"


class Base(DeclarativeBase):
    #Base class shared by all SQLAlchemy models
    pass


def create_database_engine(database_url: str | None = None) -> Engine:
    #Create an engine for SQLite foreign-key enforcement
    url = database_url or os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args)

    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


engine = create_database_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def create_tables(target_engine: Engine = engine) -> None:
    #Create every table registered on the shared metadata
    from recall_db import models  # noqa: F401

    Base.metadata.create_all(target_engine)
    _add_missing_columns(target_engine)
    _move_legacy_card_labels(target_engine)


def _move_legacy_card_labels(target_engine: Engine) -> None:
    """Move old Study-page labels (card_labels) into card_tags, the one per-card table.

    The Study page used to read and write card_labels while generation, CSV import and
    the deck editor used card_tags, so tags never showed up while reviewing. Rows are
    copied (skipping names the card already has) and then removed, so this is a no-op
    on every later startup and never re-adds a tag the user deleted.
    """
    if not inspect(target_engine).has_table("card_labels"):
        return
    with target_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO card_tags (flashcard_id, name, color) "
            "SELECT l.flashcard_id, l.name, l.color FROM card_labels l "
            "WHERE NOT EXISTS (SELECT 1 FROM card_tags t "
            "WHERE t.flashcard_id = l.flashcard_id AND t.name = l.name)"
        ))
        connection.execute(text("DELETE FROM card_labels"))


# create_all() never alters tables that already exist, so columns added after the
# first release are added here for databases created before them (SQLite only).
_ADDED_COLUMNS: dict[str, dict[str, str]] = {
    "card_labels": {"color": "VARCHAR(20) NOT NULL DEFAULT 'blue'"},
    "flashcards": {
        "needs_review": "BOOLEAN NOT NULL DEFAULT 0",
        "cloze_blank": "TEXT",
        "source_excerpt": "TEXT",
        "lecture_source_id": "INTEGER REFERENCES lecture_sources(id) ON DELETE SET NULL",
        "source_page": "INTEGER",
    },
    "decks": {
        "version": "INTEGER NOT NULL DEFAULT 1",
        "group_id": "INTEGER REFERENCES deck_groups(id) ON DELETE SET NULL",
        "is_public": "BOOLEAN NOT NULL DEFAULT 0",
        "description": "TEXT NOT NULL DEFAULT ''",
        "subject": "VARCHAR(100) NOT NULL DEFAULT ''",
    },
}


def _add_missing_columns(target_engine: Engine) -> None:
    if target_engine.dialect.name != "sqlite":
        return
    inspector = inspect(target_engine)
    with target_engine.begin() as connection:
        for table, columns in _ADDED_COLUMNS.items():
            if not inspector.has_table(table):
                continue
            existing = {column["name"] for column in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing:
                    connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {ddl}'))
