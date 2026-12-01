"""WSGI entry point for hosted deployments."""
import os

from quizsite import create_app

hosted = bool(os.getenv("VERCEL") or os.getenv("RENDER"))

if hosted and not all(os.getenv(key) for key in ("MONGODB_URI", "SECRET_KEY")):
    raise RuntimeError("Configure MONGODB_URI and SECRET_KEY before deploying Recall.")

config = {"SESSION_COOKIE_SECURE": True} if hosted else {}
if os.getenv("VERCEL"):
    config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
app = create_app(config)
