"""WSGI entry point for hosted deployments."""
import os

from quizsite import create_app

hosted = bool(os.getenv("VERCEL") or os.getenv("RENDER"))

postgres_url = os.getenv("DATABASE_URL", "")
postgres_configured = postgres_url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://"))
backend = os.getenv("RECALL_DATABASE_BACKEND")
if backend not in {None, "postgres", "mongodb"}:
    raise RuntimeError("RECALL_DATABASE_BACKEND must be postgres or mongodb.")
uses_postgres = backend == "postgres" or (backend is None and postgres_configured)
if hosted:
    if not os.getenv("SECRET_KEY"):
        raise RuntimeError("Configure SECRET_KEY before deploying Recall.")
    if uses_postgres and not postgres_configured:
        raise RuntimeError("Configure a PostgreSQL DATABASE_URL for the postgres backend.")
    if not uses_postgres and not os.getenv("MONGODB_URI"):
        raise RuntimeError("Configure MONGODB_URI for the mongodb backend.")

config = {"SESSION_COOKIE_SECURE": True} if hosted else {}
if hosted and uses_postgres:
    config["MONGODB_URI"] = None
    config["SQLALCHEMY_DATABASE_URI"] = "postgresql+psycopg://" + postgres_url.split("://", 1)[1]
if os.getenv("VERCEL"):
    config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
app = create_app(config)
