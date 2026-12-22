"""Vercel Python Serverless entrypoint exposing FastAPI ``app`` as ``main:app``."""

from app.main import app  # noqa: F401
