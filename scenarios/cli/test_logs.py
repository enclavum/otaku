"""`otaku logs`: the request, integrations, agents, system and error logs,
their days as one, printed — the newest entries, as many as `-n` asks, a
request with its answer, an integration's with its response; the agents
log one agent's lines where one is named; an empty log exits 1."""

from pathlib import Path

import pytest

from otaku.backend.app.paths import Paths
from otaku.encryption import PlainCipher
from otaku.logging import IntegrationsLog
from scenarios.support.harness import App, run_otaku

pytestmark = pytest.mark.cli

# What opens a request and the summary, as `otaku logs` prints them.
RULE = "=" * 120


class TestRequests:
    def test_the_newest_request_prints_with_what_was_sent(self, app: App) -> None:
        unreviewed(app)
        app.play("I enter the hall.")
        result = run_otaku(app.paths.root, "logs", "requests")
        assert result.returncode == 0
        assert "I enter the hall." in result.stdout
        assert "[chat]" in result.stdout  # every entry is tagged with its purpose

    def test_n_prints_as_many_of_the_newest(self, app: App) -> None:
        unreviewed(app)
        app.play("I enter the hall.")
        app.play("I go up.")
        one = run_otaku(app.paths.root, "logs", "requests", "-n", "1").stdout
        both = run_otaku(app.paths.root, "logs", "requests", "-n", "2").stdout
        # each request under a rule, the summary under one more
        assert (one.count(RULE), both.count(RULE)) == (2, 3)

    def test_an_empty_log_exits_1(self, tmp_path) -> None:
        assert run_otaku(tmp_path / "fresh", "logs", "requests").returncode == 1


class TestIntegrations:
    def test_the_newest_request_prints_with_its_response(self, tmp_path: Path) -> None:
        root = tmp_path / "state"
        sent(root, "drawing", {"url": "http://127.0.0.1:8188/prompt"}, drawing_engine="comfyui")
        result = run_otaku(root, "logs", "integrations")
        assert result.returncode == 0
        assert "drawing/comfyui" in result.stdout  # every entry is tagged with its source
        assert "http://127.0.0.1:8188/prompt" in result.stdout
        assert '"status_code": 200' in result.stdout  # its response

    def test_n_prints_as_many_of_the_newest(self, tmp_path: Path) -> None:
        root = tmp_path / "state"
        sent(root, "web_search", {"json": {"query": "the first"}})
        sent(root, "web_search", {"json": {"query": "the second"}})
        one = run_otaku(root, "logs", "integrations", "-n", "1").stdout
        both = run_otaku(root, "logs", "integrations", "-n", "2").stdout
        assert "the second" in one and "the first" not in one
        # each request under a rule
        assert (one.count(RULE), both.count(RULE)) == (1, 2)

    def test_an_empty_log_exits_1(self, tmp_path: Path) -> None:
        assert run_otaku(tmp_path / "fresh", "logs", "integrations").returncode == 1


class TestErrors:
    def test_a_contained_crash_prints_the_newest_alone_with_n(self, app: App, monkeypatch) -> None:
        def boom(chat: object, raw: object) -> None:
            raise RuntimeError("boom")

        from otaku.terminal import dispatch

        monkeypatch.setitem(dispatch.HANDLERS, "/help", boom)
        app.play("/help")
        app.play("/help")
        result = run_otaku(app.paths.root, "logs", "error")
        assert result.returncode == 0
        assert result.stdout.count("RuntimeError: boom") == 2
        newest = run_otaku(app.paths.root, "logs", "error", "-n", "1")
        assert newest.stdout.count("RuntimeError: boom") == 1

    def test_an_empty_log_exits_1(self, tmp_path) -> None:
        assert run_otaku(tmp_path / "fresh", "logs", "error").returncode == 1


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

    def test_an_agent_named_prints_its_lines_alone(self, app: App) -> None:
        for i in range(3):
            app.play(f"Turn number {i}.")
        app.play("/extract")
        result = run_otaku(app.paths.root, "logs", "agents", "extractor")
        assert result.returncode == 0
        sources = {line.split(" - ")[1].strip() for line in result.stdout.splitlines() if line}
        assert sources == {"extractor"}


class TestSystem:
    def test_the_apps_own_work_prints_and_no_agents_line(self, app: App) -> None:
        for i in range(3):
            app.play(f"Turn number {i}.")
        app.play("/extract")
        result = run_otaku(app.paths.root, "logs", "system")
        assert result.returncode == 0
        assert "daily database backup written" in result.stdout
        assert "scene close" not in result.stdout  # the agents' log has that


def unreviewed(app: App) -> None:
    """The chat's story with the supervisor off: the newest request is
    always a turn's own."""
    app.api.stories.settings.update(app.ensure_story(), "supervisor", enabled=False)


def sent(
    root: Path, integration: str, request: dict[str, object], drawing_engine: str = ""
) -> None:
    """A request an integration sent, written to the home's integrations
    log with an answer of its own."""
    paths = Paths.resolve(root)
    paths.ensure_tree()
    log = IntegrationsLog(paths.logs_dir, PlainCipher())
    request_id = log.record_request(integration, request, drawing_engine=drawing_engine)
    log.record_response(
        integration,
        request_id,
        status="ok",
        seconds=0.1,
        response={"status_code": 200, "json": {}},
        drawing_engine=drawing_engine,
    )
