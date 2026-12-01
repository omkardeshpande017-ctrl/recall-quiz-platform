from flask import Blueprint, current_app, g, jsonify, redirect, render_template, url_for
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from pymongo.errors import PyMongoError

from .models import Student, db
from .storage import mongo_database

web = Blueprint("web", __name__)

PAGES = {
    "dashboard": "Dashboard", "materials": "Learning materials", "generate": "Generate a quiz",
    "attempt": "Quiz attempt", "results": "Quiz results", "learning": "Personalized learning",
    "history": "Quiz history", "profile": "Profile and settings",
}


@web.get("/")
def home():
    return render_template("home.html", title="Study from your own notes")


@web.get("/health")
def health():
    database = mongo_database()
    try:
        if database is None:
            db.session.execute(select(Student.id).limit(1))
        else:
            database.command("ping")
    except (SQLAlchemyError, PyMongoError):
        if database is None:
            db.session.rollback()
        current_app.logger.exception("Database health check failed")
        return jsonify(status="degraded", database="unavailable"), 503, {"Cache-Control": "no-store"}
    return jsonify(status="ok", database="reachable"), 200, {"Cache-Control": "no-store"}


@web.get("/login")
@web.get("/register")
def auth():
    from flask import request

    if g.student:
        return redirect(url_for("web.page", name="dashboard"))
    mode = request.path.strip("/")
    return render_template("auth.html", title="Create account" if mode == "register" else "Sign in", mode=mode)


@web.get("/<name>")
@web.get("/<name>/<int:record_id>")
def page(name, record_id=None):
    from flask import abort

    if name not in PAGES or (name in {"attempt", "results"}) != (record_id is not None):
        abort(404)
    if not g.student:
        return redirect("/login")
    return render_template("student.html", title=PAGES[name], page=name, record_id=record_id)
