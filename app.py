"""WSGI / dev-server entrypoint.

Keeps the long-standing gunicorn target `app:app` working unchanged
(deploy/diytracker.service: ExecStart ... gunicorn -c gunicorn_conf.py app:app).
The application itself is built by the factory in diytracker/app.py.
"""

import os

from diytracker.app import create_app
from diytracker.services.analytics import start_stats_scheduler
from diytracker.services.background import start_background_jobs
from diytracker.services.scraper import start_auto_scheduler
from diytracker.services.suspect_report import start_report_scheduler

app = create_app()

# Only one process may run the background jobs (scrape scheduler, analytics
# stats refresh, suspicious-traffic report). Every process with
# ENABLE_SCRAPER=1 is a candidate; services/background.py elects one with a
# file lock, and another candidate takes over if the holder dies. Under
# gunicorn, gunicorn_conf.py sets the flag for every worker; for the dev
# server or a standalone run, set ENABLE_SCRAPER=1 yourself.
if os.environ.get("ENABLE_SCRAPER") == "1":
    start_background_jobs(
        app, (start_auto_scheduler, start_stats_scheduler, start_report_scheduler)
    )

if __name__ == "__main__":
    app.run(debug=True, port=5001)
