import logging

import bcrypt
from flask import Blueprint, current_app, jsonify, request, session

from kidsnews.database.db import get_db

logger = logging.getLogger(__name__)
auth_bp = Blueprint("auth", __name__, url_prefix="/api")


def _db_path() -> str:
    return current_app.config.get("DATABASE_PATH")


def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def _check_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


@auth_bp.route("/register", methods=["POST"])
def register():
    data = request.get_json(force=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    full_name = (data.get("full_name") or "").strip()

    if not email or not password or not full_name:
        return jsonify({"error": "email, password, and full_name are required"}), 400
    if len(password) < 8:
        return jsonify({"error": "password must be at least 8 characters"}), 400

    try:
        with get_db(_db_path()) as conn:
            cursor = conn.execute(
                "INSERT INTO parents (email, password_hash, full_name) VALUES (?, ?, ?)",
                (email, _hash_password(password), full_name),
            )
            parent_id = cursor.lastrowid
    except Exception:
        return jsonify({"error": "email already registered"}), 409

    session["parent_id"] = parent_id
    return jsonify({"id": parent_id, "email": email, "full_name": full_name}), 201


@auth_bp.route("/login", methods=["POST"])
def login():
    data = request.get_json(force=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT id, password_hash, full_name FROM parents "
            "WHERE email = ? AND is_active = 1",
            (email,),
        ).fetchone()

    if not row or not _check_password(password, row["password_hash"]):
        return jsonify({"error": "invalid email or password"}), 401

    session["parent_id"] = row["id"]
    return jsonify({"id": row["id"], "email": email, "full_name": row["full_name"]}), 200


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"message": "logged out"}), 200


@auth_bp.route("/me", methods=["GET"])
def me():
    parent_id = session.get("parent_id")
    if not parent_id:
        return jsonify({"error": "not authenticated"}), 401

    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT id, email, full_name FROM parents WHERE id = ? AND is_active = 1",
            (parent_id,),
        ).fetchone()

    if not row:
        return jsonify({"error": "not found"}), 404

    return jsonify({"id": row["id"], "email": row["email"], "full_name": row["full_name"]}), 200
