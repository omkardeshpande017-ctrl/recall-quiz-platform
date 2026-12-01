"""Storage operations shared by SQLite development and MongoDB deployments."""

from datetime import datetime

from flask import current_app
from pymongo import ASCENDING, MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError
from sqlalchemy import inspect, update
from sqlalchemy.exc import IntegrityError

from .models import Attempt, Quiz, Student, db, now


class Conflict(Exception):
    pass


def init_storage(app):
    uri = app.config.get("MONGODB_URI")
    if uri:
        client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        app.extensions["quiz_mongo"] = client[app.config["MONGODB_DATABASE"]]


def mongo_database():
    return current_app.extensions.get("quiz_mongo")


def ensure_mongo_indexes(database):
    database.student.create_index("email", unique=True)
    database.attempt.create_index("quiz_id", unique=True)
    for name in ("material", "quiz", "attempt"):
        database[name].create_index([("student_id", ASCENDING)])


def as_record(model, document):
    if document is None:
        return None
    values = {key: value for key, value in document.items() if key != "_id"}
    record = model(id=document["_id"], **values)
    if model is Attempt:
        record.quiz = get(Quiz, record.quiz_id)
    return record


def get(model, record_id):
    database = mongo_database()
    if database is None:
        return db.session.get(model, record_id)
    return as_record(model, database[model.__tablename__].find_one({"_id": record_id}))


def find(model, **filters):
    database = mongo_database()
    if database is None:
        return model.query.filter_by(**filters).first()
    return as_record(model, database[model.__tablename__].find_one(filters))


def records(model, student_id):
    database = mongo_database()
    if database is None:
        order = (Attempt.completed_at, Attempt.id) if model is Attempt else (model.id.desc(),)
        return model.query.filter_by(student_id=student_id).order_by(*order).all()
    sorting = [("completed_at", ASCENDING), ("_id", ASCENDING)] if model is Attempt else [("_id", -1)]
    return [as_record(model, doc) for doc in database[model.__tablename__].find({"student_id": student_id}).sort(sorting)]


def insert(record):
    database = mongo_database()
    if database is None:
        db.session.add(record)
        try:
            db.session.commit()
        except IntegrityError as exc:
            db.session.rollback()
            raise Conflict from exc
        return record

    mapper = inspect(type(record))
    document = {}
    for column in mapper.columns:
        if column.primary_key:
            continue
        value = getattr(record, column.key)
        if value is None and column.default is not None:
            default = column.default.arg
            value = default(None) if callable(default) else default
        if isinstance(value, datetime):
            value = value.replace(microsecond=value.microsecond // 1000 * 1000)
        document[column.key] = value
    counter = database.counters.find_one_and_update(
        {"_id": record.__tablename__}, {"$inc": {"value": 1}},
        upsert=True, return_document=ReturnDocument.AFTER,
    )
    document["_id"] = counter["value"]
    try:
        database[record.__tablename__].insert_one(document)
    except DuplicateKeyError as exc:
        raise Conflict from exc
    return as_record(type(record), document)


def save_student(student):
    database = mongo_database()
    if database is None:
        db.session.commit()
    else:
        database.student.update_one(
            {"_id": student.id},
            {"$set": {"name": student.name, "password_hash": student.password_hash,
                      "session_version": student.session_version}},
        )


def start(quiz):
    database = mongo_database()
    if database is None:
        db.session.execute(update(Quiz).where(Quiz.id == quiz.id, Quiz.started_at.is_(None)).values(started_at=now()))
        db.session.commit()
        return quiz.started_at
    database.quiz.update_one({"_id": quiz.id, "started_at": None}, {"$set": {"started_at": now()}})
    return database.quiz.find_one({"_id": quiz.id}, {"started_at": 1})["started_at"]
