#!/usr/bin/env python3
"""
Create all database tables and seed the topics lookup table.
Safe to run multiple times (uses CREATE TABLE IF NOT EXISTS and INSERT OR IGNORE).
"""
import sys
from pathlib import Path

# Allow running from the project root without installing the package
sys.path.insert(0, str(Path(__file__).parent.parent))

from kidsnews.database.db import init_db, TOPICS_SEED
from kidsnews.config import settings


def main() -> None:
    print(f"Initialising database at: {settings.database_path}")
    init_db()

    print("Tables created successfully.")
    print(f"Seeded {len(TOPICS_SEED)} topics:")
    for slug, label in TOPICS_SEED:
        print(f"  {slug:<12} → {label}")
    print("Done.")


if __name__ == "__main__":
    main()
