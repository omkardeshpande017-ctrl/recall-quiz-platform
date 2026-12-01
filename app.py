"""WSGI entry point for hosted deployments."""
import os

from quizsite import create_app

if os.getenv("VERCEL") and not all(os.getenv(key) for key in ("MONGODB_URI", "SECRET_KEY")):
    raise RuntimeError("Configure MONGODB_URI and SECRET_KEY before deploying Recall.")

app = create_app({"SESSION_COOKIE_SECURE": True, "MAX_CONTENT_LENGTH": 4 * 1024 * 1024}
                 if os.getenv("VERCEL") else None)
