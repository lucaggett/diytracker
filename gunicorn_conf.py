# /diytracker/gunicorn_conf.py
from pathlib import Path

# gunicorn executes this file before the project root is on sys.path, so the
# log paths are anchored on __file__ instead of importing diytracker.paths.
_ROOT = Path(__file__).resolve().parent

bind = "127.0.0.1:8080"
worker_class = "sync"
workers = 4
# Explicit, not gunicorn's implicit 30s: flyer extraction (services/
# flyer_extract.py) waits up to its own _TIMEOUT_S on the API and must finish
# well inside this, or the worker is killed mid-request.
timeout = 60
loglevel = "info"
accesslog = str(_ROOT / "logs" / "access_log_diytracker")
access_log_format = "%(h)s %(l)s %(u)s %(t)s %(r)s %(s)s %(b)s %(f)s %(a)s"
errorlog = str(_ROOT / "logs" / "error_log_diytracker")
