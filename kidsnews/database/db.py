import sqlite3
from contextlib import contextmanager
from pathlib import Path

# Resolved at import time; tests can override via environment variable
from kidsnews.config import settings

TOPICS_SEED = [
    ("science",  "Science"),
    ("sports",   "Sports"),
    ("world",    "World Events"),
    ("nature",   "Nature"),
    ("space",    "Space"),
    ("arts",     "Arts & Culture"),
    ("history",  "History"),
    ("health",   "Health"),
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
        conn.executemany(
            "INSERT OR IGNORE INTO topics (slug, label) VALUES (?, ?)",
            TOPICS_SEED,
        )
