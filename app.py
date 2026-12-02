"""WSGI entry point for hosted deployments."""
import os

from quizsite import create_app

hosted = bool(os.getenv("VERCEL") or os.getenv("RENDER"))

postgres_url = os.getenv("DATABASE_URL", "")
uses_postgres = postgres_url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://"))
if hosted and (not os.getenv("SECRET_KEY") or not (uses_postgres or os.getenv("MONGODB_URI"))):
    raise RuntimeError("Configure SECRET_KEY and a PostgreSQL DATABASE_URL or MONGODB_URI.")

config = {"SESSION_COOKIE_SECURE": True} if hosted else {}
if hosted and uses_postgres:
    config["MONGODB_URI"] = None
    config["SQLALCHEMY_DATABASE_URI"] = "postgresql+psycopg://" + postgres_url.split("://", 1)[1]
if os.getenv("VERCEL"):
    config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
app = create_app(config)
