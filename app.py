"""WSGI / dev-server entrypoint.

Keeps the long-standing gunicorn target `app:app` working unchanged
(deploy/diytracker.service: ExecStart ... gunicorn -c gunicorn_conf.py app:app).
The application itself is built by the factory in diytracker/app.py.

Background jobs (scraping, stats, the suspect report) do not run here: they
are `flask` commands run by systemd timers (see diytracker/cli.py).
"""

from diytracker.app import create_app

app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=5001)
