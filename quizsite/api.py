import re
import secrets
from functools import wraps

from flask import Blueprint, abort, current_app, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from . import generation, storage
from .models import Attempt, Material, Quiz, Student, db, now
from .nlp import extract, topics_for
from .personalization import DIFFICULTIES, estimate, recommend, summary

api = Blueprint("api", __name__)


def private(handler):
    @wraps(handler)
    def guarded(*args, **kwargs):
        if not g.student:
            abort(401, "Sign in to continue.")
        return handler(*args, **kwargs)

    return guarded


def body():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        abort(400, "Send a JSON object.")
    return payload


def field(payload, name, maximum, minimum=1, strip=True):
    value = payload.get(name)
    if isinstance(value, str):
        value = value.strip() if strip else value
        if minimum <= len(value) <= maximum:
            return value
    abort(400, f"{name.replace('_', ' ').capitalize()} must be {minimum}–{maximum} characters.")


def owned(model, record_id):
    record = storage.get(model, record_id)
    if not record or record.student_id != g.student.id:
        abort(404, "Record not found.")
    return record


def start_session(student):
    session.clear()
    session.update(student_id=student.id, session_version=student.session_version, csrf=secrets.token_hex(32))


@api.get("/auth/session")
def auth_session():
    return jsonify(csrf=session.setdefault("csrf", secrets.token_hex(32)))


@api.post("/auth/register")
def register():
    data = body()
    name = field(data, "name", 100)
    email = field(data, "email", 254).lower()
    password = field(data, "password", 128, 10, strip=False)
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        abort(400, "Enter a valid email address.")
    student = Student(name=name, email=email, password_hash=generate_password_hash(password))
    try:
        student = storage.insert(student)
    except storage.Conflict:
        abort(409, "That email address is already registered.")
    start_session(student)
    return jsonify(message="Account created."), 201


@api.post("/auth/login")
def login():
    data = body()
    email = field(data, "email", 254).lower()
    password = field(data, "password", 128, strip=False)
    student = storage.find(Student, email=email)
    if not student or not check_password_hash(student.password_hash, password):
        abort(401, "Email or password is incorrect.")
    start_session(student)
    return jsonify(message="Signed in.")


@api.post("/auth/logout")
@private
def logout():
    session.clear()
    return jsonify(message="Signed out.")


@api.get("/profile")
@private
def profile():
    return jsonify(name=g.student.name, email=g.student.email, stats=summary(attempts()))


@api.patch("/profile")
@private
def update_profile():
    data = body()
    g.student.name = field(data, "name", 100)
    if data.get("password"):
        current = field(data, "current_password", 128, strip=False)
        if not check_password_hash(g.student.password_hash, current):
            abort(400, "Current password is incorrect.")
        g.student.password_hash = generate_password_hash(field(data, "password", 128, 10, strip=False))
        g.student.session_version += 1
        session["session_version"] = g.student.session_version
    storage.save_student(g.student)
    return jsonify(message="Profile saved.")


def material_info(material):
    return {"id": material.id, "filename": material.filename, "topics": material.topics,
            "uploaded_at": material.uploaded_at.isoformat() + "Z"}


@api.post("/materials/upload")
@private
def upload():
    try:
        filename, pages = extract(request.files.get("file"), request.form.get("text", ""))
    except ValueError as error:
        abort(400, str(error))
    material = Material(student_id=g.student.id, filename=filename, pages=pages, topics=topics_for(pages))
    material = storage.insert(material)
    return jsonify(**material_info(material), pages=pages), 201


@api.get("/materials")
@private
def materials():
    records = storage.records(Material, g.student.id)
    return jsonify([material_info(record) for record in records])


@api.get("/materials/<int:record_id>")
@private
def material_detail(record_id):
    material = owned(Material, record_id)
    return jsonify(**material_info(material), pages=material.pages)


def quiz_info(quiz):
    return {"id": quiz.id, "topic": quiz.topic, "subject": quiz.subject, "difficulty": quiz.difficulty,
            "count": len(quiz.questions)}


@api.post("/quizzes/generate")
@private
def generate_quiz():
    data = body()
    material_id = data.get("material_id")
    count = data.get("count")
    if type(material_id) is not int or type(count) is not int or not 1 <= count <= 10:
        abort(400, "Select learning material and request 1–10 questions.")
    material = owned(Material, material_id)
    topic = field(data, "topic", 100)
    subject = field(data, "subject", 100)
    difficulty = field(data, "difficulty", 10)
    if difficulty == "Adaptive":
        difficulty = estimate(summary(attempts()), topic)["level"]
    if difficulty not in DIFFICULTIES:
        abort(400, "Choose Easy, Medium, Hard or Adaptive.")
    pages, student_id = material.pages, g.student.id
    if topic.casefold() == "whole document":
        topic = ""
    if storage.mongo_database() is None:
        db.session.rollback()
    try:
        questions = generation.generate(pages, topic, difficulty, count)
        used_whole_document = bool(topic and not questions)
        if used_whole_document:
            topic = ""
            questions = generation.generate(pages, topic, difficulty, count)
    except Exception:
        current_app.logger.exception("Quiz generation failed")
        abort(503, "The question model is unavailable. Try again later.")
    if not questions:
        abort(422, "Could not build a quiz from the material for this topic. Try Whole document to practise across all available notes, or add a passage with complete sentences.")
    quiz = Quiz(student_id=student_id, material_id=material_id, topic=topic or "Whole document", subject=subject,
                difficulty=difficulty, questions=questions)
    quiz = storage.insert(quiz)
    return jsonify(**quiz_info(quiz), requested=count,
                   used_whole_document=used_whole_document,
                   source_completions=sum(q.get("method") == "source_completion" for q in questions)), 201


@api.get("/quizzes")
@private
def quizzes():
    records = storage.records(Quiz, g.student.id)
    return jsonify([quiz_info(quiz) for quiz in records])


@api.get("/quizzes/<int:record_id>")
@private
def quiz_detail(record_id):
    quiz = owned(Quiz, record_id)
    completed = storage.find(Attempt, quiz_id=quiz.id)
    return jsonify(**quiz_info(quiz), completed=bool(completed),
                   questions=[{"prompt": question["prompt"], "options": question["options"]}
                              for question in quiz.questions])


@api.post("/quizzes/<int:record_id>/start")
@private
def start_quiz(record_id):
    quiz = owned(Quiz, record_id)
    return jsonify(started_at=storage.start(quiz).isoformat() + "Z")


def grade(quiz, selections):
    responses = []
    for question, selected in zip(quiz.questions, selections):
        responses.append({**question, "selected": selected, "is_correct": selected == question["correct"]})
    return responses


def result(attempt):
    return {**quiz_info(attempt.quiz), "score": attempt.score, "percentage": attempt.percentage,
            "seconds": attempt.seconds, "completed_at": attempt.completed_at.isoformat() + "Z"}


@api.post("/quizzes/<int:record_id>/submit")
@private
def submit(record_id):
    quiz = owned(Quiz, record_id)
    previous = storage.find(Attempt, quiz_id=quiz.id)
    if previous:
        return jsonify(**result(previous))
    selections = body().get("answers")
    if not isinstance(selections, list) or len(selections) != len(quiz.questions) or any(
        type(choice) is not int or not 0 <= choice < 4 for choice in selections
    ):
        abort(400, "Choose one valid answer for every question.")
    if not quiz.started_at:
        abort(409, "Start the quiz before submitting.")
    responses = grade(quiz, selections)
    score = sum(row["is_correct"] for row in responses)
    attempt = Attempt(student_id=g.student.id, quiz_id=quiz.id, responses=responses, score=score,
                      percentage=round(100 * score / len(responses), 1),
                      seconds=max(0, int((now() - quiz.started_at).total_seconds())))
    try:
        attempt = storage.insert(attempt)
    except storage.Conflict:
        attempt = storage.find(Attempt, quiz_id=record_id)
        if attempt is None:
            raise
    return jsonify(**result(attempt))


@api.get("/quizzes/<int:record_id>/result")
@private
def quiz_result(record_id):
    quiz = owned(Quiz, record_id)
    attempt = storage.find(Attempt, quiz_id=quiz.id)
    if attempt is None:
        abort(404, "Result not found.")
    performance = summary([attempt])
    return jsonify(
        **result(attempt), responses=attempt.responses, recommendation=recommendation(),
        breakdown={"topics": performance["topics"], "difficulty": performance["difficulty"]},
    )


def attempts():
    return storage.records(Attempt, g.student.id)


def recommendation(stats=None):
    return recommend(stats if stats is not None else summary(attempts()),
                     current_app.config["REVISE_BELOW"], current_app.config["ADVANCE_ABOVE"])


@api.get("/dashboard")
@private
def dashboard():
    records = attempts()
    stats = summary(records)
    return jsonify(name=g.student.name, stats=stats, recent=[result(row) for row in records[-5:][::-1]],
                   recommendation=recommendation(stats))


@api.get("/performance")
@private
def performance():
    return jsonify(summary(attempts()))


@api.get("/recommendations")
@private
def recommendations():
    return jsonify(recommendation())


@api.get("/history")
@private
def history():
    return jsonify([result(row) for row in reversed(attempts())])
