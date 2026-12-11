import hmac
import os
import secrets
import sqlite3
from pathlib import Path

from flask import Flask, g, jsonify, request, session
from sqlalchemy import event
from werkzeug.exceptions import HTTPException

from .models import Student, db
from . import storage


def enable_foreign_keys(connection, _):
    if isinstance(connection, sqlite3.Connection):
        connection.execute("PRAGMA foreign_keys=ON")


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        MONGODB_URI=os.getenv("MONGODB_URI"),
        MONGODB_DATABASE=os.getenv("MONGODB_DATABASE", "recall"),
        SECRET_KEY=os.getenv("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL", "sqlite:///quiz.db"),
        MAX_CONTENT_LENGTH=5 * 1024 * 1024 + 64 * 1024,
        MAX_FORM_MEMORY_SIZE=500_000,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE") == "1",
        RECALL_READ_ONLY=os.getenv("RECALL_READ_ONLY") == "1",
        REVISE_BELOW=50,
        ADVANCE_ABOVE=75,
    )
    if config:
        app.config.update(config)
    storage.init_storage(app)
    if not app.config["MONGODB_URI"]:
        Path(app.instance_path).mkdir(parents=True, exist_ok=True)
        db.init_app(app)
        with app.app_context():
            event.listen(db.engine, "connect", enable_foreign_keys)
            db.create_all()

    @app.cli.command("init-mongo")
    def init_mongo():
        database = storage.mongo_database()
        if database is None:
            raise RuntimeError("Set MONGODB_URI first.")
        storage.ensure_mongo_indexes(database)

    from .routes import web
    from .api import api

    app.register_blueprint(web)
    app.register_blueprint(api, url_prefix="/api")

    @app.before_request
    def prepare_request():
        student_id = session.get("student_id")
        g.student = storage.get(Student, student_id) if student_id else None
        if g.student and g.student.session_version != session.get("session_version"):
            session.clear()
            g.student = None
        if request.path.startswith("/api/") and request.method in {"POST", "PATCH", "DELETE"}:
            if app.config["RECALL_READ_ONLY"] and request.endpoint not in {"api.login", "api.logout"}:
                return jsonify(error="Recall is temporarily read-only during database maintenance."), 503
            expected = session.get("csrf", "")
            supplied = request.headers.get("X-CSRF-Token", "")
            if not expected or not hmac.compare_digest(expected, supplied):
                return jsonify(error="Session check failed. Refresh the page and try again."), 403

    @app.context_processor
    def template_context():
        return {"csrf_token": lambda: session.setdefault("csrf", secrets.token_hex(32))}

    @app.errorhandler(HTTPException)
    def http_error(error):
        if request.path.startswith("/api/"):
            return jsonify(error=error.description), error.code
        return error

    @app.errorhandler(500)
    def server_error(error):
        if storage.mongo_database() is None:
            db.session.rollback()
        if request.path.startswith("/api/"):
            return jsonify(error="The request could not be completed. Please try again."), 500
        return "The page could not be loaded. Please try again.", 500

    @app.after_request
    def secure_response(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
            "img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "base-uri 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if g.get("student") or request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    return app
