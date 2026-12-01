from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(254), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    session_version = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=now, nullable=False)


class Material(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.ForeignKey("student.id"), nullable=False, index=True)
    filename = db.Column(db.String(255), nullable=False)
    pages = db.Column(db.JSON, nullable=False)
    topics = db.Column(db.JSON, nullable=False)
    uploaded_at = db.Column(db.DateTime, default=now, nullable=False)


class Quiz(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.ForeignKey("student.id"), nullable=False, index=True)
    material_id = db.Column(db.ForeignKey("material.id"), nullable=False)
    subject = db.Column(db.String(100), nullable=False)
    topic = db.Column(db.String(100), nullable=False)
    difficulty = db.Column(db.String(10), nullable=False)
    questions = db.Column(db.JSON, nullable=False)
    created_at = db.Column(db.DateTime, default=now, nullable=False)
    started_at = db.Column(db.DateTime)


class Attempt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.ForeignKey("student.id"), nullable=False, index=True)
    quiz_id = db.Column(db.ForeignKey("quiz.id"), nullable=False, unique=True)
    responses = db.Column(db.JSON, nullable=False)
    score = db.Column(db.Integer, nullable=False)
    percentage = db.Column(db.Float, nullable=False)
    seconds = db.Column(db.Integer, nullable=False)
    completed_at = db.Column(db.DateTime, default=now, nullable=False)

    quiz = db.relationship(Quiz)
