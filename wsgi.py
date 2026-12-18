"""Production WSGI entry point for Gunicorn."""

from recipe_manager import create_app

app = create_app()
