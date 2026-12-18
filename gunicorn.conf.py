"""Gunicorn configuration for Recipe Manager."""

import os

host = os.environ.get("RM_HOST", "0.0.0.0")
port = os.environ.get("RM_PORT", "5000")
bind = f"{host}:{port}"

# SQLite works best with a small number of workers (2 is plenty for LAN use).
workers = int(os.environ.get("RM_WORKERS", "2"))
worker_class = "sync"
timeout = 60
graceful_timeout = 30
keepalive = 5

accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("RM_LOG_LEVEL", "info")
