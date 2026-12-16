"""Background jobs: the `flask` commands systemd runs, and the scrape state
they share with the web workers through files in instance/.
"""

import fcntl
import json
import os
import subprocess

from diytracker.services import analytics, scraper, suspect_report

COUNTS = {"created": 2, "duplicate": 1, "invalid": 0, "skipped": 3}


class TestScrapeCommand:
    def test_runs_one_scrape(self, app, monkeypatch):
        ran = []
        monkeypatch.setattr(
            scraper, "_scrape_and_import", lambda a: ran.append(a) or COUNTS
        )
        result = app.test_cli_runner().invoke(args=["scrape"])
        assert result.exit_code == 0, result.output
        assert ran == [app]
        assert "2 new" in result.output

    def test_failed_run_exits_non_zero(self, app, monkeypatch):
        monkeypatch.setattr(scraper, "_scrape_and_import", lambda a: None)
        result = app.test_cli_runner().invoke(args=["scrape"])
        assert result.exit_code != 0

    def test_skips_while_another_run_holds_the_lock(self, app, monkeypatch):
        ran = []
        monkeypatch.setattr(scraper, "_scrape_and_import", ran.append)
        with scraper.LOCK_FILE.open("a") as other_run:
            # A separate open file description conflicts like another process.
            fcntl.flock(other_run, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = app.test_cli_runner().invoke(args=["scrape"])
        assert result.exit_code == 0
        assert "already running" in result.output
        assert ran == []

    def test_lock_is_released_after_a_run(self, app, monkeypatch):
        monkeypatch.setattr(scraper, "_scrape_and_import", lambda a: COUNTS)
        runner = app.test_cli_runner()
        assert runner.invoke(args=["scrape"]).exit_code == 0
        assert "already running" not in runner.invoke(args=["scrape"]).output


class TestScrapeProgress:
    def test_progress_is_visible_during_a_run_and_gone_after(self, app, monkeypatch):
        seen = []

        def fake_run(_app):
            scraper._start_progress("Fetching sitemaps")
            scraper._update_progress(total=4, processed=1)
            seen.append((scraper.is_running(), scraper.get_progress()))
            scraper._clear_progress()
            return COUNTS

        monkeypatch.setattr(scraper, "_scrape_and_import", fake_run)
        app.test_cli_runner().invoke(args=["scrape"])

        running, progress = seen[0]
        assert running is True
        assert progress["total"] == 4
        assert progress["processed"] == 1
        assert progress["pid"] == os.getpid()
        assert scraper.is_running() is False
        assert scraper.get_progress() == {}

    def test_real_run_clears_progress_even_when_it_fails(self, app, monkeypatch):
        from diytracker.services import scrape_events

        def boom(*_args, **_kw):
            raise RuntimeError("network down")

        monkeypatch.setattr(scrape_events, "get_sitemap_event_urls", boom)
        assert scraper._scrape_and_import(app) is None
        assert not scraper.PROGRESS_FILE.exists()

    def test_progress_from_a_dead_process_is_not_running(self, app):
        # A run killed with SIGKILL never removes its file.
        dead = subprocess.Popen(["true"])  # noqa: S607
        dead.wait()
        scraper.PROGRESS_FILE.write_text(json.dumps({"pid": dead.pid, "total": 1}))
        assert scraper.is_running() is False

    def test_admin_status_reads_progress_from_another_process(
        self, app, client, admin, login
    ):
        login(admin)
        scraper.PROGRESS_FILE.write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "total": 10,
                    "processed": 5,
                    "started_at": "2026-12-08T10:00:00",
                    "phase": "Scraping events",
                }
            )
        )
        data = client.get("/admin/scrape-status").get_json()
        assert data["running"] is True
        assert data["processed"] == 5


class TestStatsCommand:
    def test_runs_every_generator_even_after_a_failure(self, app, monkeypatch):
        from diytracker.services import event_views, human_traffic, page_views

        def boom():
            raise RuntimeError("goaccess missing")

        ran = []
        monkeypatch.setattr(human_traffic, "generate_traffic_stats", boom)
        monkeypatch.setattr(
            event_views,
            "generate_event_view_stats",
            lambda: ran.append("ev") or (True, ""),
        )
        monkeypatch.setattr(
            page_views,
            "generate_page_view_stats",
            lambda: ran.append("pv") or (True, ""),
        )
        result = app.test_cli_runner().invoke(args=["stats"])
        assert ran == ["ev", "pv"]
        assert result.exit_code != 0

    def test_succeeds_when_every_generator_does(self, app, monkeypatch):
        monkeypatch.setattr(analytics, "_run_stats_job", lambda *a: True)
        assert app.test_cli_runner().invoke(args=["stats"]).exit_code == 0


class TestSuspectReportCommand:
    def test_not_due_does_nothing(self, app, monkeypatch):
        sent = []
        monkeypatch.setattr(suspect_report, "report_due", lambda a: False)
        monkeypatch.setattr(suspect_report, "maybe_send_report", sent.append)
        result = app.test_cli_runner().invoke(args=["suspect-report"])
        assert result.exit_code == 0
        assert sent == []

    def test_failed_send_exits_non_zero(self, app, monkeypatch):
        monkeypatch.setattr(suspect_report, "report_due", lambda a: True)
        monkeypatch.setattr(suspect_report, "maybe_send_report", lambda a: False)
        result = app.test_cli_runner().invoke(args=["suspect-report"])
        assert result.exit_code != 0


class TestSeedDev:
    def _run(self, app):
        return app.test_cli_runner().invoke(args=["seed-dev"])

    def test_fills_a_fresh_database(self, app, client):
        from diytracker.models import Event, ScrapedEvent, Submitter
        from diytracker.services import dev_seed
        from diytracker.services.acts import band_pages

        result = self._run(app)
        assert result.exit_code == 0, result.output
        assert Event.query.count() == len(dev_seed.EVENTS)
        assert ScrapedEvent.query.filter_by(needs_review=True).count() == 1
        assert ScrapedEvent.query.filter_by(needs_review=False).count() == 2
        assert len(band_pages()) == len(dev_seed.LOCAL_BANDS)

        admins = Submitter.query.filter_by(is_admin=True).all()
        assert [a.email for a in admins] == ["admin@example.com"]
        assert admins[0].check_password(dev_seed.DEV_PASSWORD)
        assert "Tonight in the Cellar" in client.get("/en/").get_data(as_text=True)

    def test_refuses_to_run_twice(self, app):
        from diytracker.models import Event

        assert self._run(app).exit_code == 0
        before = Event.query.count()
        assert self._run(app).exit_code != 0
        assert Event.query.count() == before

    def test_refuses_a_database_with_an_account(self, app, make_user):
        from diytracker.models import Submitter

        make_user()
        assert self._run(app).exit_code != 0
        assert Submitter.query.count() == 1

    def test_refuses_a_production_server(self, app, monkeypatch):
        from diytracker.models import Submitter

        monkeypatch.setitem(app.config, "CANONICAL_HOST", "https://diytracker.ch")
        assert self._run(app).exit_code != 0
        assert Submitter.query.count() == 0
