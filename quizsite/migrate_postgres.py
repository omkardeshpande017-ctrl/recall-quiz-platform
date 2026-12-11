"""Copy Recall records to a dedicated MongoDB database during a write freeze."""

import os
from datetime import datetime

from pymongo import MongoClient
from sqlalchemy import create_engine, select

from .models import Attempt, Material, Quiz, Student, now
from .storage import ensure_mongo_indexes

TABLES = (Student.__table__, Material.__table__, Quiz.__table__, Attempt.__table__)
MIGRATION_ID = "recall-postgres-v1"


class MigrationError(Exception):
    pass


def migrate(connection, target):
    """Verify a complete copy before marking it ready for the MongoDB backend."""
    completed = target.migrations.find_one({"_id": MIGRATION_ID})
    if completed is not None:
        return completed["counts"]
    ensure_mongo_indexes(target)
    counts = {}
    for table in TABLES:
        collection = target[table.name]
        count = highest_id = 0
        for row in connection.execute(select(table).order_by(table.c.id)).mappings():
            document = dict(row)
            record_id = document.pop("id")
            for key, value in document.items():
                if isinstance(value, datetime):
                    document[key] = value.replace(microsecond=value.microsecond // 1000 * 1000)
            collection.update_one({"_id": record_id}, {"$setOnInsert": document}, upsert=True)
            if collection.find_one({"_id": record_id}) != {"_id": record_id, **document}:
                raise MigrationError(f"Conflicting records in the {table.name} collection.")
            count += 1
            highest_id = record_id
        if collection.count_documents({}) != count:
            raise MigrationError(f"Unexpected records in the {table.name} collection.")
        target.counters.update_one({"_id": table.name}, {"$max": {"value": highest_id}}, upsert=True)
        counts[table.name] = count
    target.migrations.update_one(
        {"_id": MIGRATION_ID},
        {"$setOnInsert": {"counts": counts, "completed_at": now()}},
        upsert=True,
    )
    return counts


def main():
    source_url = os.getenv("DATABASE_URL", "")
    mongo_uri = os.getenv("MONGODB_URI")
    target_name = os.getenv("MONGODB_DATABASE")
    if not mongo_uri or not target_name:
        raise SystemExit("Set MONGODB_URI and a dedicated MONGODB_DATABASE for the migration.")
    try:
        with MongoClient(mongo_uri, serverSelectionTimeoutMS=5000) as client:
            target = client[target_name]
            completed = target.migrations.find_one({"_id": MIGRATION_ID})
            if completed is not None:
                counts = completed["counts"]
            else:
                if not source_url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
                    raise MigrationError("Set DATABASE_URL to the source PostgreSQL connection.")
                engine = create_engine(
                    "postgresql+psycopg://" + source_url.split("://", 1)[1],
                    isolation_level="REPEATABLE READ",
                )
                try:
                    with engine.begin() as connection:
                        counts = migrate(connection, target)
                finally:
                    engine.dispose()
    except MigrationError as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:
        # Do not print connection strings or document data in deployment logs.
        raise SystemExit(f"Database migration failed ({type(exc).__name__}).") from None
    print("MongoDB migration verified: " + ", ".join(f"{name}={count}" for name, count in counts.items()))


if __name__ == "__main__":
    main()
