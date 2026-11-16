"""`otaku logs`: the day-rotated request, agents, system and error logs, printed."""

import pytest

from scenarios.support.harness import App, run_otaku

pytestmark = pytest.mark.cli


class TestRequests:
    def test_todays_requests_print_what_was_sent(self, app: App) -> None:
        app.play("I enter the hall.")
        result = run_otaku(app.paths.root, "logs", "requests")
        assert result.returncode == 0
        assert "I enter the hall." in result.stdout
        assert "[chat]" in result.stdout  # every entry is tagged with its purpose

    def test_list_names_the_days(self, app: App) -> None:
        app.play("I enter the hall.")
        result = run_otaku(app.paths.root, "logs", "requests", "--list")
        assert result.returncode == 0
        assert " B" in result.stdout  # a day and its size


class TestErrors:
    def test_a_contained_crash_prints_and_a_day_without_refuses(
        self, app: App, capsys, monkeypatch
    ) -> None:
        def boom(chat: object, raw: object) -> None:
            raise RuntimeError("boom")

        from otaku.terminal import dispatch

        monkeypatch.setitem(dispatch.HANDLERS, "/help", boom)
        app.play("/help")
        result = run_otaku(app.paths.root, "logs", "error")
        assert result.returncode == 0
        assert "RuntimeError: boom" in result.stdout
        refused = run_otaku(app.paths.root, "logs", "error", "2001-01-01")
        assert refused.returncode == 1
        assert "no error log for 2001-01-01" in refused.stderr


class TestAgents:
    def test_the_agents_account_prints(self, app: App) -> None:
        for i in range(3):
            app.play(f"Turn number {i}.")
        app.play("/extract")
        result = run_otaku(app.paths.root, "logs", "agents")
        assert result.returncode == 0
        # Every job's life, alike for every agent, under its name; the
        # agent's own details beside; what decided it, under the
        # orchestrator's.
        assert "extractor" in result.stdout and "started (story" in result.stdout
        assert "finished (story" in result.stdout
        assert "scene close started (story" in result.stdout
        assert "orchestrator" in result.stdout and "the reader forced a pass" in result.stdout


class TestSystem:
    def test_the_apps_own_work_prints_and_no_agents_line(self, app: App) -> None:
        for i in range(3):
            app.play(f"Turn number {i}.")
        app.play("/extract")
        result = run_otaku(app.paths.root, "logs", "system")
        assert result.returncode == 0
        assert "daily database backup written" in result.stdout
        assert "scene close" not in result.stdout  # the agents' log has that
