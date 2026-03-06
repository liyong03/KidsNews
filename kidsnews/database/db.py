import sqlite3
from contextlib import contextmanager
from pathlib import Path

# Resolved at import time; tests can override via environment variable
from kidsnews.config import settings

TOPICS_SEED = [
    ("space",        "Space & Astronomy"),
    ("animals",      "Animals & Wildlife"),
    ("science",      "Science Discoveries"),
    ("technology",   "Tech & Gadgets"),
    ("environment",  "Climate & Environment"),
    ("history",      "History & Archaeology"),
    ("sports",       "Sports"),
    ("arts",         "Arts & Creativity"),
    ("world",        "World Events"),
    ("health",       "Health & Body"),
    ("inventions",   "Inventions & Innovation"),
    ("oceans",       "Oceans & Sea Life"),
]


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or settings.database_path
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def get_db(db_path: str | None = None):
    """Context manager that yields a connection and commits on clean exit."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_child_with_topics(child_id: int, db_path: str | None = None):
    """Load a Child dataclass with topics list. Returns None if not found."""
    from kidsnews.database.models import Child  # local import avoids circular
    with get_db(db_path) as conn:
        row = conn.execute(
            "SELECT id, parent_id, name, age, delivery_email, timezone, is_active, created_at "
            "FROM children WHERE id = ?",
            (child_id,),
        ).fetchone()
        if not row:
            return None
        topic_rows = conn.execute(
            "SELECT t.slug FROM topics t "
            "JOIN child_topics ct ON ct.topic_id = t.id "
            "WHERE ct.child_id = ?",
            (child_id,),
        ).fetchall()
    return Child(
        id=row["id"],
        parent_id=row["parent_id"],
        name=row["name"],
        age=row["age"],
        delivery_email=row["delivery_email"],
        timezone=row["timezone"],
        is_active=bool(row["is_active"]),
        created_at=row["created_at"] or "",
        topics=[r["slug"] for r in topic_rows],
    )


def init_db(db_path: str | None = None) -> None:
    """Create all tables and seed the topics lookup table."""
    path = db_path or settings.database_path
    # Ensure parent directory exists
    Path(path).parent.mkdir(parents=True, exist_ok=True)

    schema_path = Path(__file__).parent / "schema.sql"
    schema_sql = schema_path.read_text()

    with get_db(path) as conn:
        conn.executescript(schema_sql)
        # Migration: add password_hash to children if it doesn't exist yet
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(children)")}
        if "password_hash" not in cols:
            conn.execute("ALTER TABLE children ADD COLUMN password_hash TEXT")
            cols.add("password_hash")

        # Migration: widen age constraint from BETWEEN 10 AND 14 → BETWEEN 6 AND 14
        schema_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='children'"
        ).fetchone()
        if schema_row and "BETWEEN 10 AND 14" in schema_row["sql"]:
            conn.executescript("""
                PRAGMA foreign_keys = OFF;
                ALTER TABLE children RENAME TO children_old;
                CREATE TABLE children (
                    id             INTEGER PRIMARY KEY AUTOINCREMENT,
                    parent_id      INTEGER NOT NULL REFERENCES parents(id) ON DELETE CASCADE,
                    name           TEXT    NOT NULL,
                    age            INTEGER NOT NULL CHECK(age BETWEEN 6 AND 14),
                    delivery_email TEXT    NOT NULL,
                    timezone       TEXT    NOT NULL DEFAULT 'America/New_York',
                    password_hash  TEXT,
                    is_active      INTEGER NOT NULL DEFAULT 1,
                    created_at     TEXT    NOT NULL DEFAULT (datetime('now'))
                );
                INSERT INTO children SELECT * FROM children_old;
                DROP TABLE children_old;
                CREATE INDEX IF NOT EXISTS idx_children_parent ON children(parent_id);
                PRAGMA foreign_keys = ON;
            """)
        # Migration: fix deliveries FK broken by the children table rename migration.
        d_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='deliveries'"
        ).fetchone()
        if d_row and "children_old" in d_row["sql"]:
            conn.executescript("""
                PRAGMA foreign_keys = OFF;
                CREATE TABLE deliveries_new (
                    id               INTEGER PRIMARY KEY AUTOINCREMENT,
                    child_id         INTEGER NOT NULL REFERENCES children(id),
                    delivery_date    TEXT    NOT NULL,
                    status           TEXT    NOT NULL DEFAULT 'pending'
                                             CHECK(status IN ('pending','generating','sent','failed','skipped')),
                    brief_text       TEXT,
                    audio_file_path  TEXT,
                    email_message_id TEXT,
                    error_message    TEXT,
                    started_at       TEXT,
                    completed_at     TEXT,
                    UNIQUE(child_id, delivery_date)
                );
                INSERT INTO deliveries_new SELECT * FROM deliveries;
                DROP TABLE deliveries;
                ALTER TABLE deliveries_new RENAME TO deliveries;
                CREATE INDEX IF NOT EXISTS idx_deliveries_child_date
                    ON deliveries(child_id, delivery_date);
                DELETE FROM delivery_articles
                    WHERE delivery_id NOT IN (SELECT id FROM deliveries)
                       OR raw_article_id NOT IN (SELECT id FROM raw_articles);
                PRAGMA foreign_keys = ON;
            """)

        # Migration: fix child_topics FK broken by the children table rename migration.
        # When ALTER TABLE RENAME ran, SQLite auto-updated the FK reference from
        # children → children_old; then DROP TABLE children_old broke it.
        ct_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='child_topics'"
        ).fetchone()
        if ct_row and "children_old" in ct_row["sql"]:
            conn.executescript("""
                PRAGMA foreign_keys = OFF;
                CREATE TABLE child_topics_new (
                    child_id  INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
                    topic_id  INTEGER NOT NULL REFERENCES topics(id)   ON DELETE CASCADE,
                    PRIMARY KEY (child_id, topic_id)
                );
                INSERT INTO child_topics_new SELECT * FROM child_topics;
                DROP TABLE child_topics;
                ALTER TABLE child_topics_new RENAME TO child_topics;
                DELETE FROM sqlite_sequence WHERE name = 'children_old';
                PRAGMA foreign_keys = ON;
            """)

        conn.executemany(
            "INSERT OR REPLACE INTO topics (slug, label) VALUES (?, ?)",
            TOPICS_SEED,
        )
