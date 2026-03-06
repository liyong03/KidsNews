"""
Admin web UI blueprint — served at /admin/
Server-rendered Jinja2 pages for managing children and topic preferences.
"""
import bcrypt
from flask import (
    Blueprint,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from kidsnews.database.db import get_db
from kidsnews.pipeline.email_sender import _markdown_to_html

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

VALID_AGES = range(6, 15)

COMMON_TIMEZONES = [
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Los_Angeles",
    "America/Anchorage",
    "Pacific/Honolulu",
    "Europe/London",
    "Europe/Paris",
    "Asia/Tokyo",
    "Australia/Sydney",
]


def _db_path() -> str:
    return current_app.config.get("DATABASE_PATH")


def _parent_id():
    """Return the logged-in parent_id or None."""
    return session.get("parent_id")


@admin_bp.before_request
def _validate_parent_session():
    """Clear stale sessions (e.g. after DB reset) and redirect to login."""
    pid = session.get("parent_id")
    if not pid:
        return  # unauthenticated — let each route handle it
    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT id FROM parents WHERE id = ? AND is_active = 1", (pid,)
        ).fetchone()
    if not row:
        session.clear()
        return redirect(url_for("admin.login_get"))


# ── Auth ──────────────────────────────────────────────────────────────────────

@admin_bp.route("/register", methods=["GET"])
def register_get():
    if _parent_id():
        return redirect(url_for("admin.dashboard"))
    return render_template("admin/register.html", error=None)


@admin_bp.route("/register", methods=["POST"])
def register_post():
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    full_name = request.form.get("full_name", "").strip()

    if not email or not password or not full_name:
        return render_template("admin/register.html", error="All fields are required."), 400
    if len(password) < 8:
        return render_template("admin/register.html",
                               error="Password must be at least 8 characters."), 400

    try:
        with get_db(_db_path()) as conn:
            cursor = conn.execute(
                "INSERT INTO parents (email, password_hash, full_name) VALUES (?, ?, ?)",
                (email, bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(), full_name),
            )
            parent_id = cursor.lastrowid
    except Exception:
        return render_template("admin/register.html",
                               error="That email address is already registered."), 409

    session["parent_id"] = parent_id
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/login", methods=["GET"])
def login_get():
    if _parent_id():
        return redirect(url_for("admin.dashboard"))
    return render_template("admin/login.html", error=None)


@admin_bp.route("/login", methods=["POST"])
def login_post():
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT id, password_hash, full_name FROM parents "
            "WHERE email = ? AND is_active = 1",
            (email,),
        ).fetchone()

    if not row or not bcrypt.checkpw(password.encode(), row["password_hash"].encode()):
        return render_template("admin/login.html", error="Invalid email or password."), 401

    session["parent_id"] = row["id"]
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("admin.login_get"))


# ── Profile ───────────────────────────────────────────────────────────────────

@admin_bp.route("/profile", methods=["GET"])
def profile_get():
    parent_id = _parent_id()
    if not parent_id:
        return redirect(url_for("admin.login_get"))

    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT id, email, full_name FROM parents WHERE id = ? AND is_active = 1",
            (parent_id,),
        ).fetchone()

    if not row:
        return redirect(url_for("admin.login_get"))

    return render_template("admin/profile.html", parent=dict(row), success=False, error=None)


@admin_bp.route("/profile", methods=["POST"])
def profile_post():
    parent_id = _parent_id()
    if not parent_id:
        return redirect(url_for("admin.login_get"))

    full_name    = request.form.get("full_name", "").strip()
    email        = request.form.get("email", "").strip().lower()
    new_password = request.form.get("new_password", "").strip()
    cur_password = request.form.get("current_password", "")

    def _err(msg):
        return render_template("admin/profile.html",
                               parent={"full_name": full_name, "email": email},
                               success=False, error=msg), 422

    if not full_name or not email:
        return _err("Name and email are required.")

    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT email, full_name, password_hash FROM parents WHERE id = ?",
            (parent_id,),
        ).fetchone()
        if not row:
            return redirect(url_for("admin.login_get"))

        # Password change requested — verify current password first
        if new_password:
            if len(new_password) < 8:
                return _err("New password must be at least 8 characters.")
            if not bcrypt.checkpw(cur_password.encode(), row["password_hash"].encode()):
                return _err("Current password is incorrect.")

        try:
            if new_password:
                conn.execute(
                    "UPDATE parents SET full_name=?, email=?, password_hash=? WHERE id=?",
                    (full_name, email,
                     bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode(),
                     parent_id),
                )
            else:
                conn.execute(
                    "UPDATE parents SET full_name=?, email=? WHERE id=?",
                    (full_name, email, parent_id),
                )
        except Exception:
            return _err("That email address is already in use.")

    return render_template("admin/profile.html",
                           parent={"full_name": full_name, "email": email},
                           success=True, error=None)


# ── Dashboard ─────────────────────────────────────────────────────────────────

@admin_bp.route("/")
def dashboard():
    parent_id = _parent_id()
    if not parent_id:
        return redirect(url_for("admin.login_get"))

    with get_db(_db_path()) as conn:
        parent_row = conn.execute(
            "SELECT full_name FROM parents WHERE id = ?", (parent_id,)
        ).fetchone()

        # Fetch all children + their topics in one query
        rows = conn.execute(
            "SELECT c.id, c.name, c.age, c.delivery_email, c.timezone, "
            "       t.slug, t.label "
            "FROM children c "
            "LEFT JOIN child_topics ct ON ct.child_id = c.id "
            "LEFT JOIN topics t ON t.id = ct.topic_id "
            "WHERE c.parent_id = ? AND c.is_active = 1 "
            "ORDER BY c.name, t.label",
            (parent_id,),
        ).fetchall()

        # Group into child dicts
        children: dict = {}
        for row in rows:
            cid = row["id"]
            if cid not in children:
                children[cid] = {
                    "id": cid,
                    "name": row["name"],
                    "age": row["age"],
                    "delivery_email": row["delivery_email"],
                    "timezone": row["timezone"],
                    "topics": [],
                    "deliveries": [],
                }
            if row["slug"]:
                children[cid]["topics"].append({"slug": row["slug"], "label": row["label"]})

        # Fetch last 5 deliveries per child (same conn = same transaction)
        for cid in children:
            delivery_rows = conn.execute(
                "SELECT id, delivery_date, status, "
                "       (brief_text IS NOT NULL) as has_content "
                "FROM deliveries "
                "WHERE child_id = ? ORDER BY delivery_date DESC LIMIT 5",
                (cid,),
            ).fetchall()
            children[cid]["deliveries"] = [dict(r) for r in delivery_rows]

    return render_template(
        "admin/dashboard.html",
        parent_name=parent_row["full_name"] if parent_row else "",
        children=list(children.values()),
    )


# ── Delivery detail ───────────────────────────────────────────────────────────

@admin_bp.route("/deliveries/<int:delivery_id>")
def delivery_detail(delivery_id: int):
    parent_id = _parent_id()
    if not parent_id:
        return redirect(url_for("admin.login_get"))

    with get_db(_db_path()) as conn:
        # Load delivery, joining child name — also verifies ownership via parent_id
        row = conn.execute(
            "SELECT d.id, d.delivery_date, d.status, d.brief_text, "
            "       d.audio_file_path, d.email_message_id, d.error_message, "
            "       d.started_at, d.completed_at, "
            "       c.id as child_id, c.name as child_name "
            "FROM deliveries d "
            "JOIN children c ON c.id = d.child_id "
            "WHERE d.id = ? AND c.parent_id = ?",
            (delivery_id, parent_id),
        ).fetchone()
        if not row:
            abort(404)

        articles = conn.execute(
            "SELECT ra.title, ra.source_name, ra.url, ra.topic_slug "
            "FROM delivery_articles da "
            "JOIN raw_articles ra ON da.raw_article_id = ra.id "
            "WHERE da.delivery_id = ? "
            "ORDER BY da.display_order",
            (delivery_id,),
        ).fetchall()

    brief_html = _markdown_to_html(row["brief_text"]) if row["brief_text"] else None

    return render_template(
        "admin/delivery.html",
        delivery=dict(row),
        brief_html=brief_html,
        articles=[dict(a) for a in articles],
    )


@admin_bp.route("/deliveries/<int:delivery_id>/audio")
def delivery_audio(delivery_id: int):
    """Serve the local MP3 file directly in the browser."""
    parent_id = _parent_id()
    if not parent_id:
        abort(401)

    with get_db(_db_path()) as conn:
        row = conn.execute(
            "SELECT d.audio_file_path FROM deliveries d "
            "JOIN children c ON c.id = d.child_id "
            "WHERE d.id = ? AND c.parent_id = ?",
            (delivery_id, parent_id),
        ).fetchone()
        if not row or not row["audio_file_path"]:
            abort(404)

    from pathlib import Path
    # audio_file_path is relative to the project root (two levels above kidsnews/api/)
    project_root = Path(current_app.root_path).parent.parent
    audio_path = (project_root / row["audio_file_path"]).resolve()
    if not audio_path.exists():
        abort(404)
    return send_file(audio_path, mimetype="audio/mpeg")


# ── Child create ──────────────────────────────────────────────────────────────

@admin_bp.route("/children/new", methods=["GET"])
def child_new_get():
    parent_id = _parent_id()
    if not parent_id:
        return redirect(url_for("admin.login_get"))

    with get_db(_db_path()) as conn:
        all_topics = conn.execute("SELECT slug, label FROM topics ORDER BY label").fetchall()

    return render_template("admin/child_new.html",
                           all_topics=[dict(t) for t in all_topics],
                           timezones=COMMON_TIMEZONES,
                           error=None)


@admin_bp.route("/children/new", methods=["POST"])
def child_new_post():
    parent_id = _parent_id()
    if not parent_id:
        return redirect(url_for("admin.login_get"))

    name = request.form.get("name", "").strip()
    delivery_email = request.form.get("delivery_email", "").strip()
    timezone_ = request.form.get("timezone", "America/New_York")
    selected_topics = request.form.getlist("topics")
    password = request.form.get("password", "").strip()

    def _err(msg):
        with get_db(_db_path()) as conn:
            all_topics = conn.execute(
                "SELECT slug, label FROM topics ORDER BY label").fetchall()
        return render_template("admin/child_new.html",
                               all_topics=[dict(t) for t in all_topics],
                               timezones=COMMON_TIMEZONES,
                               error=msg), 422

    try:
        age = int(request.form.get("age", 0))
        if age not in VALID_AGES:
            raise ValueError
    except (TypeError, ValueError):
        return _err("Age must be between 6 and 14.")

    if not name:
        return _err("Name is required.")
    if not delivery_email:
        return _err("Delivery email is required.")
    if password and len(password) < 8:
        return _err("Password must be at least 8 characters.")

    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode() if password else None

    try:
        with get_db(_db_path()) as conn:
            # Verify parent still exists in this same connection
            if not conn.execute(
                "SELECT id FROM parents WHERE id = ? AND is_active = 1", (parent_id,)
            ).fetchone():
                session.clear()
                return redirect(url_for("admin.login_get"))

            cursor = conn.execute(
                "INSERT INTO children (parent_id, name, age, delivery_email, timezone, password_hash) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (parent_id, name, age, delivery_email, timezone_, password_hash),
            )
            child_id = cursor.lastrowid
            for slug in selected_topics:
                row = conn.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()
                if row:
                    conn.execute(
                        "INSERT OR IGNORE INTO child_topics (child_id, topic_id) VALUES (?, ?)",
                        (child_id, row["id"]),
                    )
    except Exception as exc:
        return _err(f"Could not save child: {exc}")

    return redirect(url_for("admin.dashboard"))


# ── Child edit ────────────────────────────────────────────────────────────────

@admin_bp.route("/children/<int:child_id>/edit", methods=["GET"])
def child_edit_get(child_id: int):
    parent_id = _parent_id()
    if not parent_id:
        return redirect(url_for("admin.login_get"))

    with get_db(_db_path()) as conn:
        child_row = conn.execute(
            "SELECT id, name, age, delivery_email, timezone FROM children "
            "WHERE id = ? AND parent_id = ? AND is_active = 1",
            (child_id, parent_id),
        ).fetchone()
        if not child_row:
            abort(404)

        child_topics = {
            r["slug"] for r in conn.execute(
                "SELECT t.slug FROM topics t "
                "JOIN child_topics ct ON ct.topic_id = t.id "
                "WHERE ct.child_id = ?",
                (child_id,),
            ).fetchall()
        }

        all_topics = conn.execute(
            "SELECT slug, label FROM topics ORDER BY label"
        ).fetchall()

    return render_template(
        "admin/child_edit.html",
        child=dict(child_row),
        child_topics=child_topics,
        all_topics=[dict(t) for t in all_topics],
        timezones=COMMON_TIMEZONES,
        error=None,
    )


@admin_bp.route("/children/<int:child_id>/edit", methods=["POST"])
def child_edit_post(child_id: int):
    parent_id = _parent_id()
    if not parent_id:
        return redirect(url_for("admin.login_get"))

    name = request.form.get("name", "").strip()
    delivery_email = request.form.get("delivery_email", "").strip()
    timezone_ = request.form.get("timezone", "America/New_York")
    selected_topics = request.form.getlist("topics")
    password = request.form.get("password", "").strip()

    # Validate age
    try:
        age = int(request.form.get("age", 0))
        if age not in VALID_AGES:
            raise ValueError
    except ValueError:
        return _render_edit_error(child_id, parent_id, "Age must be between 6 and 14.")

    if not name:
        return _render_edit_error(child_id, parent_id, "Name is required.")
    if password and len(password) < 8:
        return _render_edit_error(child_id, parent_id, "Password must be at least 8 characters.")

    with get_db(_db_path()) as conn:
        # Ownership check
        row = conn.execute(
            "SELECT id FROM children WHERE id = ? AND parent_id = ? AND is_active = 1",
            (child_id, parent_id),
        ).fetchone()
        if not row:
            abort(404)

        if password:
            conn.execute(
                "UPDATE children SET name=?, age=?, delivery_email=?, timezone=?, password_hash=? WHERE id=?",
                (name, age, delivery_email, timezone_,
                 bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(), child_id),
            )
        else:
            conn.execute(
                "UPDATE children SET name=?, age=?, delivery_email=?, timezone=? WHERE id=?",
                (name, age, delivery_email, timezone_, child_id),
            )

        # Replace topics atomically
        conn.execute("DELETE FROM child_topics WHERE child_id = ?", (child_id,))
        for slug in selected_topics:
            topic_row = conn.execute(
                "SELECT id FROM topics WHERE slug = ?", (slug,)
            ).fetchone()
            if topic_row:
                conn.execute(
                    "INSERT OR IGNORE INTO child_topics (child_id, topic_id) VALUES (?, ?)",
                    (child_id, topic_row["id"]),
                )

    return redirect(url_for("admin.dashboard"))


# ── Helpers ───────────────────────────────────────────────────────────────────

def _render_edit_error(child_id: int, parent_id: int, error: str):
    """Re-render the edit form with an error message."""
    with get_db(_db_path()) as conn:
        child_row = conn.execute(
            "SELECT id, name, age, delivery_email, timezone FROM children "
            "WHERE id = ? AND parent_id = ? AND is_active = 1",
            (child_id, parent_id),
        ).fetchone()
        if not child_row:
            abort(404)

        child_topics = {
            r["slug"] for r in conn.execute(
                "SELECT t.slug FROM topics t "
                "JOIN child_topics ct ON ct.topic_id = t.id "
                "WHERE ct.child_id = ?",
                (child_id,),
            ).fetchall()
        }

        all_topics = conn.execute(
            "SELECT slug, label FROM topics ORDER BY label"
        ).fetchall()

    return render_template(
        "admin/child_edit.html",
        child=dict(child_row),
        child_topics=child_topics,
        all_topics=[dict(t) for t in all_topics],
        timezones=COMMON_TIMEZONES,
        error=error,
    ), 422
