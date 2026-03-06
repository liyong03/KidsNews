import logging
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, request, session

from kidsnews.api.auth import _hash_password
from kidsnews.database.db import get_db
from kidsnews.pipeline.runner import PipelineRunner

logger = logging.getLogger(__name__)
children_bp = Blueprint("children", __name__, url_prefix="/api/children")

VALID_AGES = range(6, 15)


def _db_path() -> str:
    return current_app.config.get("DATABASE_PATH")


def _require_auth():
    """Return parent_id from session, or None if unauthenticated."""
    return session.get("parent_id")


def _get_topic_ids(conn, slugs: list[str]) -> list[int]:
    ids = []
    for slug in slugs:
        row = conn.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()
        if row:
            ids.append(row["id"])
    return ids


@children_bp.route("", methods=["GET"])
def list_children():
    parent_id = _require_auth()
    if not parent_id:
        return jsonify({"error": "not authenticated"}), 401

    with get_db(_db_path()) as conn:
        rows = conn.execute(
            "SELECT id, name, age, delivery_email, timezone, is_active, created_at "
            "FROM children WHERE parent_id = ? ORDER BY name",
            (parent_id,),
        ).fetchall()

    return jsonify([dict(r) for r in rows]), 200


@children_bp.route("", methods=["POST"])
def create_child():
    parent_id = _require_auth()
    if not parent_id:
        return jsonify({"error": "not authenticated"}), 401

    data = request.get_json(force=True) or {}
    name = (data.get("name") or "").strip()
    delivery_email = (data.get("delivery_email") or "").strip()
    timezone_ = data.get("timezone", "America/New_York")
    topics = data.get("topics", [])
    password = data.get("password") or ""

    if not name or not delivery_email:
        return jsonify({"error": "name and delivery_email are required"}), 400

    try:
        age = int(data.get("age", 0))
        if age not in VALID_AGES:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"error": "age must be between 6 and 14"}), 400

    if password and len(password) < 8:
        return jsonify({"error": "password must be at least 8 characters"}), 400

    password_hash = _hash_password(password) if password else None

    with get_db(_db_path()) as conn:
        cursor = conn.execute(
            "INSERT INTO children (parent_id, name, age, delivery_email, timezone, password_hash) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (parent_id, name, age, delivery_email, timezone_, password_hash),
        )
        child_id = cursor.lastrowid
        topic_ids = _get_topic_ids(conn, topics)
        if topic_ids:
            conn.executemany(
                "INSERT OR IGNORE INTO child_topics (child_id, topic_id) VALUES (?, ?)",
                [(child_id, tid) for tid in topic_ids],
            )

    return jsonify({
        "id": child_id, "name": name, "age": age,
        "delivery_email": delivery_email, "topics": topics,
    }), 201


@children_bp.route("/<int:child_id>", methods=["GET"])
def get_child(child_id: int):
    parent_id = _require_auth()
    if not parent_id:
        return jsonify({"error": "not authenticated"}), 401

    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT id, name, age, delivery_email, timezone, is_active, created_at "
            "FROM children WHERE id = ? AND parent_id = ?",
            (child_id, parent_id),
        ).fetchone()

    if not row:
        return jsonify({"error": "not found"}), 404

    return jsonify(dict(row)), 200


@children_bp.route("/<int:child_id>", methods=["PUT"])
def update_child(child_id: int):
    parent_id = _require_auth()
    if not parent_id:
        return jsonify({"error": "not authenticated"}), 401

    data = request.get_json(force=True) or {}

    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT id FROM children WHERE id = ? AND parent_id = ?",
            (child_id, parent_id),
        ).fetchone()
        if not row:
            return jsonify({"error": "not found"}), 404

        allowed = ("name", "age", "delivery_email", "timezone")
        updates = {k: v for k, v in data.items() if k in allowed}

        if "password" in data:
            pw = data["password"] or ""
            if len(pw) < 8:
                return jsonify({"error": "password must be at least 8 characters"}), 400
            updates["password_hash"] = _hash_password(pw)

        if "age" in updates:
            try:
                updates["age"] = int(updates["age"])
                if updates["age"] not in VALID_AGES:
                    raise ValueError
            except (TypeError, ValueError):
                return jsonify({"error": "age must be between 6 and 14"}), 400

        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE children SET {set_clause} WHERE id = ?",
                list(updates.values()) + [child_id],
            )

        if "topics" in data:
            conn.execute("DELETE FROM child_topics WHERE child_id = ?", (child_id,))
            topic_ids = _get_topic_ids(conn, data["topics"])
            if topic_ids:
                conn.executemany(
                    "INSERT OR IGNORE INTO child_topics (child_id, topic_id) VALUES (?, ?)",
                    [(child_id, tid) for tid in topic_ids],
                )

    return jsonify({"id": child_id, **updates}), 200


@children_bp.route("/<int:child_id>", methods=["DELETE"])
def delete_child(child_id: int):
    parent_id = _require_auth()
    if not parent_id:
        return jsonify({"error": "not authenticated"}), 401

    with get_db(_db_path()) as conn:
        result = conn.execute(
            "UPDATE children SET is_active = 0 WHERE id = ? AND parent_id = ?",
            (child_id, parent_id),
        )
        if result.rowcount == 0:
            return jsonify({"error": "not found"}), 404

    return jsonify({"message": "child deactivated"}), 200


@children_bp.route("/<int:child_id>/test-send", methods=["POST"])
def test_send(child_id: int):
    parent_id = _require_auth()
    if not parent_id:
        return jsonify({"error": "not authenticated"}), 401

    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT id FROM children WHERE id = ? AND parent_id = ? AND is_active = 1",
            (child_id, parent_id),
        ).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404

    date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        runner = PipelineRunner(db_path=_db_path(), dry_run=True)
        delivery = runner.run_for_child(child_id, date)
        return jsonify({
            "status": delivery.status,
            "delivery_date": delivery.delivery_date,
        }), 200
    except Exception as exc:
        logger.error("test-send failed for child=%s: %s", child_id, exc)
        return jsonify({"error": str(exc)}), 500
