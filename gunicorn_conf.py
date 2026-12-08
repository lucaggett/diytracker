# /diytracker/gunicorn_conf.py
import os
from pathlib import Path

# gunicorn executes this file before the project root is on sys.path, so the
# log paths are anchored on __file__ instead of importing diytracker.paths.
_ROOT = Path(__file__).resolve().parent

bind = "127.0.0.1:8080"
worker_class = "sync"
workers = 4
loglevel = "info"
accesslog = str(_ROOT / "logs" / "access_log_diytracker")
access_log_format = "%(h)s %(l)s %(u)s %(t)s %(r)s %(s)s %(b)s %(f)s %(a)s"
errorlog = str(_ROOT / "logs" / "error_log_diytracker")


def post_fork(server, worker):  # noqa: ARG001 - gunicorn hook signature
    # Every worker is a candidate for the background jobs (scrape scheduler,
    # analytics stats refresh, suspect report); app.py hands them to
    # services/background.py, which lets exactly one worker run them through a
    # file lock. When that worker dies or is recycled, the lock is released
    # and a surviving worker takes the jobs over within a minute.
    os.environ["ENABLE_SCRAPER"] = "1"
