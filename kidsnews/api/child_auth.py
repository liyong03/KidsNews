import logging

import bcrypt
from flask import Blueprint, current_app, jsonify, request, session

from kidsnews.database.db import get_db

logger = logging.getLogger(__name__)
child_auth_bp = Blueprint("child_auth", __name__, url_prefix="/api/child")


def _db_path() -> str:
    return current_app.config.get("DATABASE_PATH")


def _require_child_auth():
    return session.get("child_id")


def _check_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


def _get_topic_ids(conn, slugs: list[str]) -> list[int]:
    ids = []
    for slug in slugs:
        row = conn.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()
        if row:
            ids.append(row["id"])
    return ids


@child_auth_bp.route("/login", methods=["POST"])
def child_login():
    data = request.get_json(force=True) or {}
    delivery_email = (data.get("delivery_email") or "").strip().lower()
    password = data.get("password") or ""

    if not delivery_email or not password:
        return jsonify({"error": "delivery_email and password are required"}), 400

    with get_db(_db_path()) as conn:
        rows = conn.execute(
            "SELECT id, name, password_hash FROM children "
            "WHERE delivery_email = ? AND is_active = 1",
            (delivery_email,),
        ).fetchall()

    if not rows:
        return jsonify({"error": "invalid email or password"}), 401

    # Support multiple children sharing the same delivery email — find by password match
    matched = None
    any_password_set = False
    for row in rows:
        if row["password_hash"]:
            any_password_set = True
            if _check_password(password, row["password_hash"]):
                matched = row
                break

    if not any_password_set:
        return jsonify({"error": "no password set — ask your parent"}), 403

    if not matched:
        return jsonify({"error": "invalid email or password"}), 401

    session["child_id"] = matched["id"]
    return jsonify({"id": matched["id"], "name": matched["name"]}), 200


@child_auth_bp.route("/logout", methods=["POST"])
def child_logout():
    session.pop("child_id", None)
    return jsonify({"message": "logged out"}), 200


@child_auth_bp.route("/me", methods=["GET"])
def child_me():
    child_id = _require_child_auth()
    if not child_id:
        return jsonify({"error": "not authenticated"}), 401

    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT id, name, age FROM children WHERE id = ? AND is_active = 1",
            (child_id,),
        ).fetchone()
        if not row:
            return jsonify({"error": "not found"}), 404

        topic_rows = conn.execute(
            "SELECT t.slug FROM topics t "
            "JOIN child_topics ct ON ct.topic_id = t.id "
            "WHERE ct.child_id = ?",
            (child_id,),
        ).fetchall()

    return jsonify({
        "id": row["id"],
        "name": row["name"],
        "age": row["age"],
        "topics": [r["slug"] for r in topic_rows],
    }), 200


@child_auth_bp.route("/me", methods=["PATCH"])
def child_update_me():
    child_id = _require_child_auth()
    if not child_id:
        return jsonify({"error": "not authenticated"}), 401

    data = request.get_json(force=True) or {}

    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT id FROM children WHERE id = ? AND is_active = 1", (child_id,)
        ).fetchone()
        if not row:
            return jsonify({"error": "not found"}), 404

        if "name" in data:
            name = (data["name"] or "").strip()
            if not name:
                return jsonify({"error": "name cannot be empty"}), 400
            conn.execute("UPDATE children SET name = ? WHERE id = ?", (name, child_id))

        if "topics" in data:
            conn.execute("DELETE FROM child_topics WHERE child_id = ?", (child_id,))
            topic_ids = _get_topic_ids(conn, data["topics"])
            if topic_ids:
                conn.executemany(
                    "INSERT OR IGNORE INTO child_topics (child_id, topic_id) VALUES (?, ?)",
                    [(child_id, tid) for tid in topic_ids],
                )

    return jsonify({"message": "updated"}), 200
