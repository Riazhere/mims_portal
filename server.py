"""Local WSGI entry point for Gunicorn and PythonAnywhere."""
from app import create_app

app = create_app()
