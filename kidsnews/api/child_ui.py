"""
Child-facing web UI — served at /child/
Server-rendered pages for kids to log in and manage their own profile.
"""
import bcrypt
from flask import (
    Blueprint,
    current_app,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from kidsnews.database.db import get_db

child_ui_bp = Blueprint("child_ui", __name__, url_prefix="/child")


def _db_path() -> str:
    return current_app.config.get("DATABASE_PATH")


def _child_id():
    return session.get("child_id")


def _load_child(conn, child_id: int):
    return conn.execute(
        "SELECT id, name, age FROM children WHERE id = ? AND is_active = 1",
        (child_id,),
    ).fetchone()


def _load_topics(conn, child_id: int):
    return conn.execute(
        "SELECT t.slug, t.label FROM topics t "
        "JOIN child_topics ct ON ct.topic_id = t.id "
        "WHERE ct.child_id = ? ORDER BY t.label",
        (child_id,),
    ).fetchall()


# ── Auth ──────────────────────────────────────────────────────────────────────

@child_ui_bp.route("/login", methods=["GET"])
def login_get():
    if _child_id():
        return redirect(url_for("child_ui.profile"))
    return render_template("child/login.html", error=None)


@child_ui_bp.route("/login", methods=["POST"])
def login_post():
    delivery_email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if not delivery_email or not password:
        return render_template("child/login.html", error="Email and password are required."), 400

    with get_db(_db_path()) as conn:
        rows = conn.execute(
            "SELECT id, name, password_hash FROM children "
            "WHERE delivery_email = ? AND is_active = 1",
            (delivery_email,),
        ).fetchall()

    if not rows:
        return render_template("child/login.html", error="Invalid email or password."), 401

    # Support multiple children sharing the same delivery email — find by password match
    matched = None
    any_password_set = False
    for row in rows:
        if row["password_hash"]:
            any_password_set = True
            if bcrypt.checkpw(password.encode(), row["password_hash"].encode()):
                matched = row
                break

    if not any_password_set:
        return render_template(
            "child/login.html",
            error="No password set yet — ask your parent to set one for you.",
        ), 403

    if not matched:
        return render_template("child/login.html", error="Invalid email or password."), 401

    session["child_id"] = matched["id"]
    return redirect(url_for("child_ui.profile"))


@child_ui_bp.route("/logout")
def logout():
    session.pop("child_id", None)
    return redirect(url_for("child_ui.login_get"))


# ── Profile ───────────────────────────────────────────────────────────────────

@child_ui_bp.route("/")
@child_ui_bp.route("/profile")
def profile():
    child_id = _child_id()
    if not child_id:
        return redirect(url_for("child_ui.login_get"))

    with get_db(_db_path()) as conn:
        row = _load_child(conn, child_id)
        if not row:
            session.pop("child_id", None)
            return redirect(url_for("child_ui.login_get"))
        topics = _load_topics(conn, child_id)

    return render_template(
        "child/profile.html",
        child=dict(row),
        topics=[dict(t) for t in topics],
    )


# ── Edit ──────────────────────────────────────────────────────────────────────

@child_ui_bp.route("/edit", methods=["GET"])
def edit_get():
    child_id = _child_id()
    if not child_id:
        return redirect(url_for("child_ui.login_get"))

    with get_db(_db_path()) as conn:
        row = _load_child(conn, child_id)
        if not row:
            session.pop("child_id", None)
            return redirect(url_for("child_ui.login_get"))

        child_topics = {
            r["slug"] for r in conn.execute(
                "SELECT t.slug FROM topics t "
                "JOIN child_topics ct ON ct.topic_id = t.id WHERE ct.child_id = ?",
                (child_id,),
            ).fetchall()
        }
        all_topics = conn.execute(
            "SELECT slug, label FROM topics ORDER BY label"
        ).fetchall()

    return render_template(
        "child/edit.html",
        child=dict(row),
        child_topics=child_topics,
        all_topics=[dict(t) for t in all_topics],
        error=None,
    )


@child_ui_bp.route("/edit", methods=["POST"])
def edit_post():
    child_id = _child_id()
    if not child_id:
        return redirect(url_for("child_ui.login_get"))

    name = request.form.get("name", "").strip()
    selected_topics = request.form.getlist("topics")

    def _err(msg):
        with get_db(_db_path()) as conn:
            row = _load_child(conn, child_id)
            all_topics = conn.execute(
                "SELECT slug, label FROM topics ORDER BY label"
            ).fetchall()
        return render_template(
            "child/edit.html",
            child=dict(row) if row else {},
            child_topics=set(selected_topics),
            all_topics=[dict(t) for t in all_topics],
            error=msg,
        ), 422

    if not name:
        return _err("Name cannot be empty.")

    with get_db(_db_path()) as conn:
        conn.execute("UPDATE children SET name = ? WHERE id = ?", (name, child_id))
        conn.execute("DELETE FROM child_topics WHERE child_id = ?", (child_id,))
        for slug in selected_topics:
            row = conn.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()
            if row:
                conn.execute(
                    "INSERT OR IGNORE INTO child_topics (child_id, topic_id) VALUES (?, ?)",
                    (child_id, row["id"]),
                )

    return redirect(url_for("child_ui.profile"))
