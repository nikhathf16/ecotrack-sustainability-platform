"""Vercel Python Function entry point for the existing FastAPI application.

The existing application remains the source of truth for authentication,
carbon calculations, validation, and persistence. Startup does not run migrations.
"""
from app.main import app
