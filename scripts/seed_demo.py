#!/usr/bin/env python3
"""
Insert a demo parent and child for local development and testing.
Idempotent — skips creation if the demo email already exists.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import bcrypt
from kidsnews.database.db import get_db, init_db
from kidsnews.config import settings

DEMO_PARENT = {
    "email": "parent@demo.com",
    "password": "demo1234",
    "full_name": "Demo Parent",
}

DEMO_CHILD = {
    "name": "Alex",
    "age": 12,
    "delivery_email": "alex@demo.com",
    "timezone": "America/New_York",
    "topics": ["science", "space"],
}


def main() -> None:
    init_db()

    with get_db() as conn:
        # Check if demo parent already exists
        existing = conn.execute(
            "SELECT id FROM parents WHERE email = ?", (DEMO_PARENT["email"],)
        ).fetchone()

        if existing:
            print(f"Demo parent '{DEMO_PARENT['email']}' already exists — skipping.")
            parent_id = existing["id"]
        else:
            password_hash = bcrypt.hashpw(
                DEMO_PARENT["password"].encode(), bcrypt.gensalt()
            ).decode()
            cursor = conn.execute(
                "INSERT INTO parents (email, password_hash, full_name) VALUES (?, ?, ?)",
                (DEMO_PARENT["email"], password_hash, DEMO_PARENT["full_name"]),
            )
            parent_id = cursor.lastrowid
            print(f"Created parent: {DEMO_PARENT['email']} (id={parent_id})")

        # Check if demo child already exists
        existing_child = conn.execute(
            "SELECT id FROM children WHERE parent_id = ? AND name = ?",
            (parent_id, DEMO_CHILD["name"]),
        ).fetchone()

        if existing_child:
            print(f"Demo child '{DEMO_CHILD['name']}' already exists — skipping.")
            child_id = existing_child["id"]
        else:
            cursor = conn.execute(
                """INSERT INTO children (parent_id, name, age, delivery_email, timezone)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    parent_id,
                    DEMO_CHILD["name"],
                    DEMO_CHILD["age"],
                    DEMO_CHILD["delivery_email"],
                    DEMO_CHILD["timezone"],
                ),
            )
            child_id = cursor.lastrowid
            print(f"Created child: {DEMO_CHILD['name']} (id={child_id})")

            # Link topics
            for slug in DEMO_CHILD["topics"]:
                topic = conn.execute(
                    "SELECT id FROM topics WHERE slug = ?", (slug,)
                ).fetchone()
                if topic:
                    conn.execute(
                        "INSERT OR IGNORE INTO child_topics (child_id, topic_id) VALUES (?, ?)",
                        (child_id, topic["id"]),
                    )
            print(f"  Topics: {', '.join(DEMO_CHILD['topics'])}")

    print("Seed complete.")
    print(f"\nDemo credentials:")
    print(f"  Parent email : {DEMO_PARENT['email']}")
    print(f"  Password     : {DEMO_PARENT['password']}")
    print(f"  Child name   : {DEMO_CHILD['name']}, age {DEMO_CHILD['age']}")
    print(f"  Delivery to  : {DEMO_CHILD['delivery_email']}")


if __name__ == "__main__":
    main()
