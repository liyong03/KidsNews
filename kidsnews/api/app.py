from flask import Flask

from kidsnews.config import settings


def create_app(db_path: str | None = None) -> Flask:
    """Flask application factory.

    Args:
        db_path: Optional SQLite DB path override (useful in tests).
                 Defaults to settings.database_path.
    """
    app = Flask(__name__, template_folder="../templates")
    app.secret_key = settings.secret_key

    # Store db_path in app config so blueprints can access it
    app.config["DATABASE_PATH"] = db_path or settings.database_path

    from kidsnews.api.admin import admin_bp
    from kidsnews.api.auth import auth_bp
    from kidsnews.api.children import children_bp

    app.register_blueprint(admin_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(children_bp)

    return app
