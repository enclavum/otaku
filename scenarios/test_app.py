"""The launch itself (`otaku.app`): the home folder it opens, the key
ceremony and what it seals, the backup snapshots and the logs it prunes,
what a delete leaves in the database, resuming over a story that is
gone, and the purge that `otaku uninstall` asks for.

Encryption runs the real path end to end — the "command" KEK provider
with a scripted retrieve_command — so these stories prove the core
principle, not a stub: sealed bytes on disk, a wrong key refused, a
missing keystore refused BEFORE the ceremony could mint over it."""

import base64
import importlib
import itertools
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import otaku
from otaku import encryption, envvars, home_folder
from otaku import logging as otaku_logging
from otaku import prompts as prompts_mod
from otaku.backend import launch as backend_launch
from otaku.backend.api import Api, ModelRef, ModelRole
from otaku.backend.app.paths import Paths
from otaku.backend.app.pictures import services as backend_files
from otaku.backend.story.agents import orchestrator as story_agents
from otaku.backend.story.messages.schemas import RawFile
from otaku.encryption import Cipher, EncryptionError, PlainCipher
from otaku.formatting import toml_string
from otaku.prompts.migrations import PAST
from otaku.settings import config as config_mod
from otaku.settings import providers as providers_mod
from otaku.settings.migrations import surgery
from otaku.store import DatabaseError, Store, is_encrypted
from otaku.store import migrations as store_migrations
from otaku.store.database import Database, check_value
from otaku.store.files import FileStore, FileType
from otaku.store.migrations import v2 as store_v2
from otaku.store.migrations import v3 as store_v3
from otaku.store.migrations import v4 as store_v4
from otaku.store.migrations import v5 as store_v5
from otaku.store.migrations import v6 as store_v6
from otaku.store.migrations import v10 as store_v10
from otaku.store.migrations import v11 as store_v11
from otaku.store.migrations import v12 as store_v12
from otaku.store.migrations import v13 as store_v13
from otaku.store.migrations import v14 as store_v14
from otaku.store.migrations import v15 as store_v15
from otaku.store.migrations import v17 as store_v17
from otaku.store.pictures import Attachment, CardPicture, CardPictureKind
from otaku.store.schema import SCHEMA_DDL, SCHEMA_VERSION, Message
from otaku.store.story import StoryMode, StorySettingDB
from otaku.terminal.tty import BOLD, RESET
from scenarios.support import server as scripted
from scenarios.support.harness import App, launch, run_otaku, set_config, set_config_provider
from scenarios.support.server import ModelServer

FILES_KEY = b"k" * 32  # the folder scenarios' raw keys; KEY below is the config's base64
FILES_OTHER_KEY = b"o" * 32
CAT = b"\xff\xd8 not a real jpeg, but the store never looks"
THUMB = b"thumb bytes"
CAT_PHOTO = Path(__file__).parent / "fixtures" / "cat.jpg"
# A web search's request as the integrations log keeps it.
SEARCHED = {"method": "POST", "url": "https://search.test/q", "json": {"query": "river"}}


def load_config(paths: Paths):
    """The launch's config step alone (`backend.launch._load_config`): the
    first run's files written and every file migrated as a launch does,
    nothing more of the launch; returns (Config, the providers.toml
    sections, resolved plain where a key is sealed the file-key way these
    scenarios seal)."""
    backend_launch._load_config(paths)
    cfg = config_mod.load(paths.config_file)
    providers = providers_mod.load(paths.providers_file)
    return cfg, providers


# What opens a crash in the error log, and a request and the summary
# `otaku logs` shows.
RULE = "=" * 120
KEY = base64.b64encode(b"k" * 32).decode()
OTHER_KEY = base64.b64encode(b"x" * 32).decode()


class TestHomeFolder:
    """Where otaku keeps everything: the folder the environment names,
    the first of `OTAKU_HOME`, `OTAKU_DATA_DIR` and `OTAKU_CONFIG_DIR`
    set; else a git checkout's own `data/` once it has one, `~/.otaku`
    where it exists, a checkout's `data/`, and `~/.otaku`."""

    def test_otaku_home_comes_before_the_older_names(self, monkeypatch, tmp_path) -> None:
        _names_home(
            monkeypatch,
            OTAKU_HOME=str(tmp_path / "home"),
            OTAKU_DATA_DIR=str(tmp_path / "data"),
            OTAKU_CONFIG_DIR=str(tmp_path / "config"),
        )
        assert home_folder() == tmp_path / "home"

    def test_the_older_names_follow_in_their_order(self, monkeypatch, tmp_path) -> None:
        _names_home(
            monkeypatch,
            OTAKU_HOME="",
            OTAKU_DATA_DIR=str(tmp_path / "data"),
            OTAKU_CONFIG_DIR=str(tmp_path / "config"),
        )
        assert home_folder() == tmp_path / "data"
        _names_home(monkeypatch, OTAKU_CONFIG_DIR=str(tmp_path / "config"))
        assert home_folder() == tmp_path / "config"

    def test_a_folder_a_caller_names_comes_before_the_environments(
        self, monkeypatch, tmp_path
    ) -> None:
        _names_home(monkeypatch, OTAKU_HOME=str(tmp_path / "home"))
        assert home_folder(tmp_path / "mine") == tmp_path / "mine"
        assert Paths.resolve(tmp_path / "mine").root == tmp_path / "mine"

    def test_the_environments_folder_comes_before_both_defaults(
        self, monkeypatch, tmp_path
    ) -> None:
        _machine(monkeypatch, tmp_path, is_checkout=True, own_made=True, default_made=True)
        _names_home(monkeypatch, OTAKU_HOME=str(tmp_path / "home"))
        assert Paths.resolve().root == tmp_path / "home"

    def test_a_checkouts_own_folder_once_it_has_one(self, monkeypatch, tmp_path) -> None:
        _, own = _machine(monkeypatch, tmp_path, is_checkout=True, own_made=True, default_made=True)
        assert Paths.resolve().root == own

    def test_an_existing_default_before_a_checkout_without_its_own(
        self, monkeypatch, tmp_path
    ) -> None:
        # A checkout from before checkouts kept their own keeps its data.
        default, _ = _machine(
            monkeypatch, tmp_path, is_checkout=True, own_made=False, default_made=True
        )
        assert Paths.resolve().root == default

    def test_a_checkout_with_neither_makes_its_own(self, monkeypatch, tmp_path) -> None:
        _, own = _machine(
            monkeypatch, tmp_path, is_checkout=True, own_made=False, default_made=False
        )
        assert Paths.resolve().root == own

    def test_an_install_takes_the_default(self, monkeypatch, tmp_path) -> None:
        default, _ = _machine(
            monkeypatch, tmp_path, is_checkout=False, own_made=False, default_made=False
        )
        assert Paths.resolve().root == default


class TestEncryption:
    def test_content_is_sealed_on_disk(self, server: ModelServer, tmp_path) -> None:
        root = tmp_path / "state"
        set_encryption(root, KEY)
        app = launch(root, server)
        try:
            app.play("I enter the hall.")
        finally:
            app.close()
        raw = _at_rest(app.paths.database_file)
        assert b"I enter the hall." not in raw
        assert scripted.CHAT_REPLY.encode() not in raw
        assert is_encrypted(app.paths.database_file) is True
        # The request log is sealed the same way — the recorded answer
        # included, which protects exactly what the database protects.
        for logfile in (app.paths.root / "logs").rglob("*"):
            if logfile.is_file():
                raw_log = logfile.read_bytes()
                assert b"I enter the hall." not in raw_log
                assert scripted.CHAT_REPLY.encode() not in raw_log

    def test_provider_none_stores_readable_plain_text(self, app: App) -> None:
        app.play("I enter the hall.")
        app.close()
        raw = _at_rest(app.paths.database_file)
        assert b"I enter the hall." in raw
        assert is_encrypted(app.paths.database_file) is False

    def test_the_right_key_reopens_the_story(self, server: ModelServer, tmp_path) -> None:
        root = tmp_path / "state"
        set_encryption(root, KEY)
        app = launch(root, server)
        app.play("I enter the hall.")
        app.close()
        relaunched = launch(root, server)
        try:
            assert [m.body for m in relaunched.messages] == [
                "I enter the hall.",
                scripted.CHAT_REPLY,
            ]
        finally:
            relaunched.close()

    def test_logs_decrypt_with_the_key(self, server: ModelServer, tmp_path) -> None:
        root = tmp_path / "state"
        set_encryption(root, KEY)
        app = launch(root, server)
        app.play("I enter the hall.")
        app.close()
        result = run_otaku(root, "logs", "requests")
        assert result.returncode == 0
        assert "I enter the hall." in result.stdout

    def test_a_wrong_key_is_refused(self, server: ModelServer, tmp_path) -> None:
        root = tmp_path / "state"
        set_encryption(root, KEY)
        launch(root, server).close()
        set_encryption(root, OTHER_KEY)
        with pytest.raises(EncryptionError, match="Could not unlock"):
            launch(root, server)

    def test_a_missing_keystore_is_refused_before_the_ceremony(
        self, server: ModelServer, tmp_path
    ) -> None:
        # Unlocking without the keystore would mint a fresh key OVER the
        # sealed rows, making them permanently unreadable — refused first.
        root = tmp_path / "state"
        set_encryption(root, KEY)
        app = launch(root, server)
        app.play("I enter the hall.")
        app.close()
        app.paths.keys_file.unlink()
        with pytest.raises(EncryptionError, match="is missing"):
            launch(root, server)


class TestBackups:
    def test_a_daily_snapshot_appears_on_reopen(self, server: ModelServer, tmp_path) -> None:
        root = tmp_path / "state"
        app = launch(root, server)
        app.play("I enter the hall.")
        app.close()
        relaunched = launch(root, server)
        relaunched.close()
        assert any(app.paths.backups_dir.iterdir())

    def test_a_backup_that_cannot_be_written_is_said_not_only_logged(
        self, server: ModelServer, tmp_path
    ) -> None:
        # A snapshot that did not happen is the user's business: they are
        # one crash away from needing it. The launch says so before the
        # banner, and the system log keeps the same fact.
        root = tmp_path / "state"
        app = launch(root, server)
        app.play("I enter the hall.")
        app.close()
        # The backups dir replaced by a file: the daily VACUUM INTO cannot land.
        for stale in app.paths.backups_dir.iterdir():
            stale.unlink()
        app.paths.backups_dir.rmdir()
        app.paths.backups_dir.write_text("not a directory", encoding="utf-8")

        relaunched = launch(root, server)
        try:
            assert any(
                "backup failed" in notice
                for notice in relaunched.api.app.get().launch_facts.notices
            )
        finally:
            relaunched.close()

    def test_the_newest_snapshots_are_kept_the_ladders_among_them(
        self, server: ModelServer, tmp_path
    ) -> None:
        # One count for both kinds, by when each was written: today's,
        # then yesterday's, then a migration's from a day and a half ago.
        root = tmp_path / "state"
        launch(root, server).close()
        backups_dir = Paths.resolve(root).backups_dir
        planted = _plant_snapshots(backups_dir)
        set_config(root, backups=4)
        launch(root, server).close()
        kept = {_snapshot_name(0), _snapshot_name(1), "history-schema-v14.db", _snapshot_name(2)}
        assert {path.name for path in backups_dir.iterdir()} == kept | {planted}

    def test_zero_takes_none_and_keeps_none(self, server: ModelServer, tmp_path) -> None:
        root = tmp_path / "state"
        launch(root, server).close()
        backups_dir = Paths.resolve(root).backups_dir
        planted = _plant_snapshots(backups_dir)
        set_config(root, backups=0)
        launch(root, server).close()
        assert [path.name for path in backups_dir.iterdir()] == [planted]

    def test_an_open_beside_the_launchs_takes_and_prunes_nothing(self, tmp_path) -> None:
        # The worker's own connection: the snapshots are the launch's.
        paths = _state(tmp_path)
        _plant_snapshots(paths.backups_dir)
        before = sorted(path.name for path in paths.backups_dir.iterdir())
        _open(paths).close()
        assert sorted(path.name for path in paths.backups_dir.iterdir()) == before


class TestLogs:
    """The logs keep `[logs] days` of files, today the first, pruned at
    launch; 0 turns the request, agents and system logs off, and the
    error log keeps a week of its own. A line of the agents or the system
    log reads `<time> - <source> - <LEVEL> - <message>`, local time to the
    second and the level padded, the agents' source padded too; a crash
    opens under a rule, its time and context then its traceback, a blank
    line after it. Each log reads back its newest entries, oldest first —
    a line each, a crash whole, a request with its answer — or all it
    keeps, and the new ones as they are written; the agents log one
    agent's alone where one is named."""

    def test_the_days_past_the_kept_are_pruned_at_launch(
        self, server: ModelServer, tmp_path
    ) -> None:
        root = tmp_path / "state"
        launch(root, server).close()
        set_config(root, log_days=3)
        logs_dir = Paths.resolve(root).logs_dir
        _plant_logs(logs_dir, ages=(0, 2, 3, 30))
        launch(root, server).close()
        kept = {_day(0), _day(2)}
        assert _log_days(logs_dir) == {
            "requests": kept,
            "agents": kept,
            "system": kept,
            "error": kept,
        }

    def test_a_line_stands_in_columns(self, tmp_path) -> None:
        logs = tmp_path / "logs"
        otaku_logging.SystemLog(logs).record("daily database backup written")
        otaku_logging.AgentsLog(logs).record(
            "extractor", "started (story 3)", otaku_logging.LogLevel.WARNING
        )
        stamp = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d"
        (system,) = _lines(logs, "system")
        assert re.fullmatch(rf"{stamp} - system - INFO    - daily database backup written", system)
        (agents,) = _lines(logs, "agents")
        assert re.fullmatch(rf"{stamp} - extractor    - WARNING - started \(story 3\)", agents)

    def test_a_crash_opens_under_a_rule_its_traceback_a_blank_line_after(self, tmp_path) -> None:
        logs = tmp_path / "logs"
        _crash(logs, 2)
        lines = next(logs.glob("error-*.log")).read_text(encoding="utf-8").splitlines()
        rules = [at for at, line in enumerate(lines) if line == RULE]
        assert len(rules) == 2
        assert all(lines[at + 1] == "" for at in rules)
        assert all(
            re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d llamacpp \[load\]", lines[at + 2])
            for at in rules
        )
        assert "\n".join(lines).count("RuntimeError: boom\n") == 2

    def test_the_newest_lines_read_back_oldest_first(self, tmp_path) -> None:
        logs = tmp_path / "logs"
        for n in range(5):
            otaku_logging.SystemLog(logs).record(f"line {n}")
        shown = otaku_logging.SystemLog(logs).render(2)
        assert [line.rsplit(" - ", 1)[1] for line in shown] == ["line 3", "line 4"]
        assert len(otaku_logging.SystemLog(logs).render(None)) == 5

    def test_every_day_reads_back_as_one_log(self, tmp_path) -> None:
        logs = tmp_path / "logs"
        logs.mkdir()
        (logs / f"system-{_day(1)}.log").write_text("yesterday\n", encoding="utf-8")
        otaku_logging.SystemLog(logs).record("today")
        shown = otaku_logging.SystemLog(logs).render(None)
        assert shown[0] == "yesterday" and shown[1].endswith(" - today")
        assert otaku_logging.SystemLog(logs).render(1)[0].endswith(" - today")

    def test_a_crash_reads_back_whole_an_older_files_together(self, tmp_path) -> None:
        logs = tmp_path / "logs"
        logs.mkdir()
        older = "=== 2026-11-10 10:00:00 unhandled\nTraceback (most recent call last):\n"
        (logs / f"error-{_day(1)}.log").write_text(older, encoding="utf-8")
        _crash(logs, 2)
        newest = otaku_logging.ErrorLog(logs).render(1)
        assert newest[0] == RULE and newest.count(RULE) == 1
        assert sum(line == "RuntimeError: boom" for line in newest) == 1
        every = otaku_logging.ErrorLog(logs).render(None)
        assert every[:2] == older.splitlines() and every.count(RULE) == 2

    def test_the_agents_log_reads_one_agents_lines_where_one_is_named(self, tmp_path) -> None:
        logs = tmp_path / "logs"
        written = otaku_logging.AgentsLog(logs)
        for source in ("supervisor", "extractor", "supervisor", "orchestrator"):
            written.record(source, f"by {source}")
        named = otaku_logging.AgentsLog(logs, agent="supervisor").render(None)
        assert [line.rsplit(" - ", 1)[1] for line in named] == ["by supervisor"] * 2
        assert len(otaku_logging.AgentsLog(logs, agent="supervisor").render(1)) == 1
        assert otaku_logging.AgentsLog(logs, agent="warm-up").render(None) == []

    def test_a_followed_log_gives_the_lines_written_from_then_on(self, tmp_path) -> None:
        logs = tmp_path / "logs"
        otaku_logging.SystemLog(logs).record("before")
        follow = otaku_logging.SystemLog(logs).follow()
        later = threading.Timer(0.3, lambda: otaku_logging.SystemLog(logs).record("after"))
        later.start()
        assert next(follow).endswith(" - after")
        later.join()

    def test_zero_turns_the_request_and_system_logs_off(
        self, server: ModelServer, tmp_path
    ) -> None:
        root = tmp_path / "state"
        launch(root, server).close()
        set_config(root, log_days=0)
        logs_dir = Paths.resolve(root).logs_dir
        _plant_logs(logs_dir, ages=(0, 6, 7))
        app = launch(root, server)
        app.play("I enter the hall.")
        backend_launch.system_log(root).record("app update finished")  # what `otaku update` writes
        app.close()
        assert _log_days(logs_dir) == {"error": {_day(0), _day(6)}}


class TestRequestLog:
    """The request log pairs every request with its answer: what came
    back, how long it took, what it cost — the day's profile, readable
    without running anything again."""

    def test_an_answer_is_filed_under_its_request(self, app: App) -> None:
        app.play("I enter the hall.")
        entries = _request_log(app)
        request = next(e for e in entries if e.get("kind") != "answer" and e["purpose"] == "chat")
        assert request["request_id"]
        answer = next(
            e
            for e in entries
            if e.get("kind") == "answer" and e["request_id"] == request["request_id"]
        )
        assert answer["status"] == "ok"
        assert answer["seconds"] >= 0
        assert "first_token_seconds" in answer
        assert (answer["prompt_tokens"], answer["completion_tokens"]) == (7, 5)  # scripted
        assert answer["body"]["text"] == scripted.CHAT_REPLY

    def test_a_failed_stream_records_its_outcome_and_the_partial(self, app: App) -> None:
        app.server.fail_after = 1
        app.play("I enter the hall.")
        answer = next(e for e in _request_log(app) if e.get("kind") == "answer")
        assert answer["status"].startswith("failed")
        assert answer["body"]["text"]  # what had arrived rides the record

    def test_the_newest_requests_read_back_with_their_answers_and_a_summary(self, app: App) -> None:
        # no review beside the turns: the newest request is the turn's own
        app.api.stories.settings.update(app.ensure_story(), "supervisor", enabled=False)
        app.play("I enter the hall.")
        app.play("I go up.")
        shown = backend_launch.request_log(app.paths.root).render(1)
        sent = "\n".join(shown)
        assert "I go up." in sent and "I enter the hall." in sent  # the newest, history and all
        assert scripted.CHAT_REPLY in sent  # its answer
        # three blocks, each under a rule: the request, the summary after it
        assert shown.count(RULE) == 2
        summary = shown[shown.index(RULE, shown.index(RULE) + 1) :]
        assert any("chat" in line for line in summary)

    def test_reading_it_writes_nothing_in_the_home_folder(self, tmp_path) -> None:
        home = tmp_path / "fresh"
        home.mkdir()
        assert backend_launch.request_log(home).render(None) == []
        assert list(home.iterdir()) == []


class TestIntegrationsLog:
    """The integrations log pairs every request an integration sends with
    the response to it — under the integration — its bodies sealed in an
    encrypted home, and reads them back paired, the newest last."""

    def test_a_response_is_filed_under_its_request(self, tmp_path) -> None:
        log = otaku_logging.IntegrationsLog(_state(tmp_path).logs_dir, PlainCipher())
        request_id = log.record_request("web_search", SEARCHED)
        log.record_response(
            "web_search",
            request_id,
            status="ok",
            seconds=0.25,
            response={"status_code": 200, "json": {"results": []}},
        )
        request, response = _integrations_log(tmp_path)
        assert request["integration"] == "web_search"
        assert request["body"] == SEARCHED
        assert response["kind"] == "response" and response["request_id"] == request_id
        assert (response["status"], response["seconds"]) == ("ok", 0.25)
        assert response["body"] == {"status_code": 200, "json": {"results": []}}

    def test_an_encrypted_homes_bodies_are_sealed_and_read_back(self, tmp_path) -> None:
        log = otaku_logging.IntegrationsLog(_state(tmp_path).logs_dir, Cipher(FILES_KEY))
        request_id = log.record_request("web_search", {"json": {"query": "the secret river"}})
        log.record_response("web_search", request_id, status="ok", seconds=0.1, response={})
        assert all("body" not in entry for entry in _integrations_log(tmp_path))
        written = "".join(
            path.read_text(encoding="utf-8") for path in _state(tmp_path).logs_dir.iterdir()
        )
        assert "secret river" not in written
        shown = "\n".join(log.render(None))
        assert "the secret river" in shown and "web_search" in shown

    def test_the_newest_requests_read_back_with_their_responses(self, tmp_path) -> None:
        log = otaku_logging.IntegrationsLog(_state(tmp_path).logs_dir, PlainCipher())
        for query in ("first", "second"):
            request_id = log.record_request("web_search", {"json": {"query": query}})
            log.record_response(
                "web_search", request_id, status="ok", seconds=0.1, response={"n": query}
            )
        shown = "\n".join(log.render(1))
        assert "second" in shown and "first" not in shown
        assert shown.index('"query": "second"') < shown.index('"n": "second"')


class TestDatabaseGuard:
    def test_a_foreign_file_is_refused_with_the_curated_message(
        self, server: ModelServer, tmp_path
    ) -> None:
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        paths.database_file.write_bytes(b"this is not a database")
        with pytest.raises(DatabaseError, match="move the file aside"):
            launch(tmp_path / "state", server)

    def test_a_crashed_first_run_heals_as_fresh(self, server: ModelServer, tmp_path) -> None:
        """Creation is one transaction: a crash rolls back to a valid,
        table-less file — which the next launch treats as fresh, instead
        of refusing it forever."""
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        conn = sqlite3.connect(paths.database_file)
        conn.execute("CREATE TABLE husk (id INTEGER PRIMARY KEY)")
        conn.execute("DROP TABLE husk")
        conn.commit()
        conn.close()
        launch(tmp_path / "state", server).close()  # launching IS the assertion


class TestDeletedContent:
    """A delete leaves no trace of what it removed in the database file;
    a launch rewrites a file a quarter free — what deletes left there
    before, gone — unless another otaku is writing to it, and says so."""

    def test_a_deleted_storys_text_leaves_the_file(self, app: App) -> None:
        marker = f"Vermilion-{secrets.token_hex(8)}"
        app.server.script = lambda body: f"The {marker} " + "lantern light " * 600
        app.play("I enter the hall.")
        story_id = app.story_id
        assert story_id is not None
        app.api.stories.delete(story_id)
        app.close()
        assert marker.encode() not in app.paths.database_file.read_bytes()
        # SQLite builds differ in what a delete leaves by default: every
        # connection otaku opens says it itself.
        conn = Database.connect(app.paths.database_file)
        try:
            assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1
        finally:
            conn.close()

    def test_a_launch_rewrites_a_file_a_quarter_free(self, server: ModelServer, tmp_path) -> None:
        root = tmp_path / "state"
        launch(root, server).close()
        database = Paths.resolve(root).database_file
        marker = _left_by_old_deletes(database, rows=1500)
        size = database.stat().st_size
        launch(root, server).close()
        assert _free_pages(database) == 0
        assert database.stat().st_size < size
        assert marker not in database.read_bytes()

    def test_the_rewrite_is_said(self, tmp_path) -> None:
        paths = _state(tmp_path)
        Database.open(paths.database_file, PlainCipher(), backups_dir=paths.backups_dir).close()
        _left_by_old_deletes(paths.database_file, rows=1500)
        db = Database.open(paths.database_file, PlainCipher(), backups_dir=paths.backups_dir)
        try:
            note = db.vacuum()
        finally:
            db.close()
        assert note is not None and note.show

    def test_under_a_quarter_free_nothing_is_rewritten(self, tmp_path) -> None:
        paths = _state(tmp_path)
        Database.open(paths.database_file, PlainCipher(), backups_dir=paths.backups_dir).close()
        _left_by_old_deletes(paths.database_file, rows=1500, share=0.1)
        free = _free_pages(paths.database_file)
        db = Database.open(paths.database_file, PlainCipher(), backups_dir=paths.backups_dir)
        try:
            assert db.vacuum() is None
        finally:
            db.close()
        assert _free_pages(paths.database_file) == free > 0

    def test_another_otaku_writing_puts_it_off_to_the_next_launch(self, tmp_path) -> None:
        paths = _state(tmp_path)
        Database.open(paths.database_file, PlainCipher(), backups_dir=paths.backups_dir).close()
        _left_by_old_deletes(paths.database_file, rows=1500)
        free = _free_pages(paths.database_file)
        other = sqlite3.connect(paths.database_file, isolation_level=None)
        db = Database.open(paths.database_file, PlainCipher(), backups_dir=paths.backups_dir)
        try:
            other.execute("BEGIN IMMEDIATE")
            started = time.monotonic()
            skipped = db.vacuum()
            assert time.monotonic() - started < 1  # never waits for the writer
            assert skipped is not None and not skipped.show  # the log's alone
            # Later writes still wait for another otaku, as before.
            assert db.conn.execute("PRAGMA busy_timeout").fetchone()[0] > 0
            other.execute("COMMIT")
            assert _free_pages(paths.database_file) == free
            vacuumed = db.vacuum()
        finally:
            db.close()
            other.close()
        assert vacuumed is not None and vacuumed.show
        assert _free_pages(paths.database_file) == 0


class TestSchemaMigration:
    """The versioned ladder in store/migrations.py: its docstring's case
    table, held here — the store and the files are what running the app
    cannot show."""

    def test_a_v1_database_migrates_and_the_story_survives(self, tmp_path) -> None:
        paths = _v1_database(tmp_path / "state")
        store = _open(paths)
        try:
            assert any(f"(v1 → v{SCHEMA_VERSION})" in note.show for note in store.notes)
            (message,) = store.stories.get_messages(1)
            # The v1 `framing` column reads back through the renamed one.
            assert (message.body, message.template) == ("I enter.", "TPL")
            # The v5 `attachments` column trails: a v1 row reads NULL there,
            # which is a turn without pictures.
            assert message.attachments == ()
            # The v1 character reads whole through the widened row: the
            # added `profile` column trails, so nothing shifted into it.
            (keeper,) = store.characters.list(1)
            assert (keeper.name, keeper.description, keeper.profile) == (
                "Keeper",
                "warden of the gate",
                None,
            )
            # The v3 rebuild copied the derivative rows whole: the scene
            # and the Keeper's journal crossed the table recreation.
            ids = store.stories.get_messages_ids(1)
            (scene,) = store.scenes.get_current(1, ids)
            assert scene.summary == "The entry."
            assert store.journals.get_current(1, ids)[keeper.id].state == "at the gate"
            # The v6 `settings` column trails the story's row: a v1 story
            # reads none, takes some, and the table v6 created answers.
            assert store.stories.get_settings(1) == ()
            asking = StorySettingDB("questions", enabled=True)
            store.stories.set_setting(1, asking)
            assert store.stories.get_settings(1) == (asking,)
            # The row carries them, as a message carries its attachments.
            assert store.stories.get(1).settings == (asking,)
            assert store.settings.get("shared_reminder") == ""
            # The v7 `mode` column trails the row: a v1 row reads its
            # DEFAULT there, a turn written in chat mode.
            assert message.mode is StoryMode.CHAT
            # The v9 `provider` and `model` columns trail the three
            # derivatives: a v1 row reads NULL there — nothing recorded
            # which model made it.
            (journal,) = store.journals.list(1)
            for row in (scene, keeper, journal):
                assert (row.provider, row.model) == (None, None)
            # The v10 `card_id` trails the cast: a v1 character reads NULL
            # there — linked to no card — and the library v10 created is empty
            # until the reader fills it.
            assert keeper.card_id is None
            assert store.cards.list() == []
            card = store.cards.add("Keeper")
            store.characters.set_card_id(keeper.id, card)
            assert store.characters.list(1)[0].card_id == card
            # The v12 fork point trails the story's row: a v1 story was
            # forked from nothing, and reads NULL there.
            assert store.stories.get(1).forked_from_message_id is None
        finally:
            store.close()
        # Step 7 wrote nothing into the rows it found: a record shorter
        # than the schema reads the column's DEFAULT, and no build before
        # it had a story mode.
        conn = sqlite3.connect(paths.database_file)
        try:
            read = conn.execute("SELECT id, mode FROM messages ORDER BY id").fetchall()
        finally:
            conn.close()
        assert read == [(1, "chat"), (2, "chat"), (3, "chat")]
        assert _meta_version(paths) == SCHEMA_VERSION

    def test_a_migration_that_ran_is_reported_at_launch(
        self, server: ModelServer, tmp_path
    ) -> None:
        # The ladder moved the user's database under them — they are told
        # before the banner, not left to find it in the log.
        root = tmp_path / "state"
        _v1_database(root)
        app = launch(root, server)
        try:
            assert any("migrated" in notice for notice in app.api.app.get().launch_facts.notices)
        finally:
            app.close()

    def test_a_current_database_opens_silently(self, tmp_path) -> None:
        paths = _v1_database(tmp_path / "state")
        _open(paths).close()
        second = _open(paths)
        try:
            assert not any("migrated" in note.text for note in second.notes)
        finally:
            second.close()

    def test_migrated_equals_fresh_byte_for_byte(self, tmp_path) -> None:
        # THE invariant the mechanism hangs on: steps transform an old
        # database into exactly what schema.py creates from scratch.
        migrated = _v1_database(tmp_path / "old")
        _open(migrated).close()
        fresh = Paths.resolve(tmp_path / "new")
        fresh.ensure_tree()
        _open(fresh).close()
        assert _master(migrated) == _master(fresh)

    def test_the_pre_migration_backup_preserves_version_1(self, tmp_path) -> None:
        paths = _v1_database(tmp_path / "state")
        _open(paths).close()
        backup = paths.backups_dir / "history-schema-v1.db"
        assert backup.exists()
        conn = sqlite3.connect(backup)
        version = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        ddl = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'messages'").fetchone()
        conn.close()
        assert version[0] == "1"
        assert "framing" in ddl[0]  # the old shape, restorable

    def test_the_widened_check_admits_card(self, tmp_path) -> None:
        paths = _v1_database(tmp_path / "state")
        conn = sqlite3.connect(paths.database_file)
        with pytest.raises(sqlite3.IntegrityError):
            _insert_kind(conn, "card")  # v1 refuses — the CHECK is live
        conn.close()
        _open(paths).close()
        conn = sqlite3.connect(paths.database_file)
        _insert_kind(conn, "card")  # v2 admits it
        with pytest.raises(sqlite3.IntegrityError):
            _insert_kind(conn, "nonsense")  # the tripwire survives the widening
        conn.close()

    def test_the_widened_checks_admit_a_tool_turn(self, tmp_path) -> None:
        paths = _v1_database(tmp_path / "state")
        conn = sqlite3.connect(paths.database_file)
        with pytest.raises(sqlite3.IntegrityError):
            _insert_row(conn, "tool", "tool")  # v1 refuses — the CHECKs are live
        conn.close()
        _open(paths).close()
        conn = sqlite3.connect(paths.database_file)
        _insert_row(conn, "tool", "tool")  # v8 admits the tool's turn, role and kind
        with pytest.raises(sqlite3.IntegrityError):
            _insert_row(conn, "narrator", "dialogue")  # the tripwire survives the widening
        conn.close()

    def test_a_newer_database_is_refused(self, tmp_path) -> None:
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        _open(paths).close()
        conn = sqlite3.connect(paths.database_file)
        conn.execute("UPDATE meta SET value = '99' WHERE key = 'schema_version'")
        conn.commit()
        conn.close()
        with pytest.raises(DatabaseError, match="newer otaku"):
            _open(paths)

    def test_a_failed_step_leaves_version_1_unharmed(self, tmp_path, monkeypatch) -> None:
        def boom(conn: sqlite3.Connection) -> None:
            conn.execute("DELETE FROM messages")  # damage that MUST roll back
            raise RuntimeError("boom")

        paths = _v1_database(tmp_path / "state")
        monkeypatch.setitem(store_migrations._STEPS, 2, boom)
        with pytest.raises(DatabaseError, match="unharmed at version 1"):
            _open(paths)
        assert _meta_version(paths) == "1"
        conn = sqlite3.connect(paths.database_file)
        assert conn.execute("SELECT count(*) FROM messages").fetchone()[0] == 3
        conn.close()

    def test_the_frozen_v1_is_what_the_release_shipped(self) -> None:
        """The non-circular check: the step's precondition constant against
        the schema the v0.2.2 tag actually shipped — the one comparison a
        fixture built FROM the constant can never make. Skips where the
        tag is not reachable (a shallow clone, an sdist)."""
        proc = subprocess.run(
            ["git", "show", "v0.2.2:otaku/store/schema.py"],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode != 0:
            pytest.skip("the v0.2.2 tag is not reachable here")
        shipped = proc.stdout
        for table, frozen in (
            ("messages", store_v2._V1_MESSAGES),
            ("characters", store_v2._V1_CHARACTERS),
            ("scenes", store_v3._V2_SCENES),
            ("journals", store_v3._V2_JOURNALS),
            # token_usage shipped unchanged from v1 through v3, so the
            # v4 step's precondition is checkable against the same tag.
            ("token_usage", store_v4._V3_TOKEN_USAGE),
            # stories shipped unchanged from v1 through v5: step 6's too.
            ("stories", store_v6._V5_STORIES),
        ):
            start = shipped.index(f"CREATE TABLE {table}")
            end = shipped.index(");", start) + 1
            assert shipped[start:end] == frozen, table

    def test_the_frozen_v4_is_what_the_release_shipped(self) -> None:
        """The same non-circular check for step 5's precondition, against
        the schema the v0.5.0 tag shipped (version 4)."""
        proc = subprocess.run(
            ["git", "show", "v0.5.0:otaku/store/schema.py"],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode != 0:
            pytest.skip("the v0.5.0 tag is not reachable here")
        shipped = proc.stdout
        start = shipped.index("CREATE TABLE messages")
        end = shipped.index(");", start) + 1
        assert shipped[start:end] == store_v5._V4_MESSAGES

    def test_the_frozen_v9_is_what_the_release_shipped(self) -> None:
        """Step 10's precondition against the schema the v0.7.0 tag shipped
        (version 9): the cast the library link is appended to."""
        proc = subprocess.run(
            ["git", "show", "v0.7.0:otaku/store/schema.py"],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode != 0:
            pytest.skip("the v0.7.0 tag is not reachable here")
        shipped = proc.stdout
        start = shipped.index("CREATE TABLE characters")
        end = shipped.index(");", start) + 1
        assert shipped[start:end] == store_v10._V9_CHARACTERS

    def test_the_frozen_v14_is_what_the_release_shipped(self) -> None:
        """Step 15's precondition against the schema the v0.9.0 tag shipped
        (version 14): the cards the original file is appended to."""
        proc = subprocess.run(
            ["git", "show", "v0.9.0:otaku/store/schema.py"],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode != 0:
            pytest.skip("the v0.9.0 tag is not reachable here")
        shipped = proc.stdout
        start = shipped.index("CREATE TABLE cards")
        end = shipped.index(");", start) + 1
        assert shipped[start:end] == store_v15._V14_CARDS

    def test_every_version_has_its_step_in_a_module_of_its_own(self) -> None:
        # The ladder finds its steps by name — a module `vN`, its `to_N` —
        # so a version raised without its module fails here, not at a launch.
        versions = list(range(2, int(SCHEMA_VERSION) + 1))
        assert sorted(store_migrations._STEPS) == versions
        for version in versions:
            module = importlib.import_module(f"otaku.store.migrations.v{version}")
            assert store_migrations._STEPS[version] is getattr(module, f"to_{version}")

    def test_the_ladder_resumes_from_where_it_stamped(self, tmp_path, monkeypatch) -> None:
        paths = _v1_database(tmp_path / "state")
        monkeypatch.setitem(store_migrations._STEPS, 3, _raise)
        with pytest.raises(DatabaseError, match="unharmed at version 2"):
            _open(paths)
        assert _meta_version(paths) == "2"  # step 2 committed and stamped
        monkeypatch.setitem(store_migrations._STEPS, 3, store_v3.to_3)
        resumed = _open(paths)
        try:
            assert any(f"(v2 → v{SCHEMA_VERSION})" in note.show for note in resumed.notes)
        finally:
            resumed.close()
        assert _meta_version(paths) == SCHEMA_VERSION

    def test_step_11_orders_the_cards_as_they_were_made(self, tmp_path) -> None:
        # A version-10 library had no order of the reader's: the step numbers
        # its cards in the order they were made — a later move it cannot know.
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            ids = [store.cards.add(name) for name in ("zed", "Alma", "Bo")]
            store.cards.set_order([ids[2], ids[0], ids[1]])
        finally:
            store.close()
        _taken_back(paths, 10)
        store = _open(paths)
        try:
            assert [card.name for card in store.cards.list()] == ["zed", "Alma", "Bo"]
        finally:
            store.close()

    def test_step_12_finds_where_each_fork_was_cut(self, tmp_path, monkeypatch) -> None:
        # No fork before step 12 recorded its cut: the step works it out
        # from the copies — through a branch of the source's own beside
        # the copied chain, a fork's own turns after it, and a fork of a
        # fork — and leaves it unknown where the source is gone.
        _ticking(monkeypatch)
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            source = store.stories.add("A")
            ids = [_say(store, source, f"turn {n}") for n in range(1, 5)]
            store.stories.set_head(source, ids[1], expected_head=ids[-1])
            _say(store, source, "another third turn")
            fork = store.stories.fork(source, from_message_id=ids[2])
            on = _say(store, fork, "the fork goes on")
            again = store.stories.fork(fork)
            gone = store.stories.fork(source, from_message_id=ids[0])
            orphan = store.stories.fork(gone)
            store.stories.delete(gone)
            cuts = {fork: ids[2], again: on, orphan: None}
            # a fork records its own cut from now on
            assert {f: store.stories.get(f).forked_from_message_id for f in (fork, again)} == {
                fork: ids[2],
                again: on,
            }
        finally:
            store.close()
        _taken_back(paths, 11)
        store = _open(paths)
        try:
            assert {f: store.stories.get(f).forked_from_message_id for f in cuts} == cuts
        finally:
            store.close()

    def test_step_13_keeps_each_profile_under_its_new_name(self, tmp_path) -> None:
        # A rename in place: a library card's fields and a story character's
        # copy read back whole under `profile`.
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            card = store.cards.add("Maren", profile="description = 'A keeper.'")
            story = store.stories.add("A")
            copy = "user = 'Ada'\n\ndescription = 'A keeper.'"
            store.characters.add(story, "Maren", profile=copy, card_id=card)
        finally:
            store.close()
        _taken_back(paths, 12)
        store = _open(paths)
        try:
            assert store.cards.get(card).profile == "description = 'A keeper.'"
            assert [c.profile for c in store.characters.list(story)] == [copy]
        finally:
            store.close()

    def test_step_14_counts_a_plain_librarys_words_and_admits_a_chapter(self, tmp_path) -> None:
        # A version-13 row has no count: on a plain database the step counts
        # every row — a tool's result as none, a Chinese or Japanese
        # character as a word — and a chapter's row may be stored after it.
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            story = store.stories.add("A")
            _say(store, story, "The keeper waits at the gate.")
            _say(store, story, "雨が降る")
            result = Message(
                role="tool", kind="tool", body="three more words", provider="web-search"
            )
            store.stories.append(story, result, after=store.stories.get_head(story))
        finally:
            store.close()
        _taken_back(paths, 13)
        store = _open(paths)
        try:
            (listing,) = store.stories.list()
            assert listing.word_count == 6 + 4
            chapter = Message(role="user", kind="chapter", body="/chapter The Flood")
            store.stories.append(story, chapter, after=store.stories.get_head(story))
        finally:
            store.close()

    def test_step_14_leaves_an_encrypted_librarys_words_uncounted(self, tmp_path) -> None:
        # A step never holds the cipher: the rows it found stay uncounted,
        # and a row written since is counted as it lands.
        paths = _state(tmp_path)
        store = _sealed(paths)
        try:
            story = store.stories.add("A")
            _say(store, story, "The keeper waits at the gate.")
        finally:
            store.close()
        _taken_back(paths, 13)
        store = _sealed(paths)
        try:
            assert store.stories.list()[0].word_count == 0
            _say(store, story, "She opens it.")
            assert store.stories.list()[0].word_count == 3
        finally:
            store.close()

    def test_step_15_keeps_no_card_file_and_reads_every_picture_as_a_portrait(
        self, tmp_path
    ) -> None:
        # A version-14 card kept no file it came from, and recorded its
        # pictures without a kind: after the step it keeps none, and each
        # picture reads as the portrait every one was.
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            card = store.cards.add("Maren")
        finally:
            store.close()
        _taken_back(paths, 14)
        recorded = {"file": "crd-0001-20261011-0b7e44d1.png", "width": 4, "height": 4, "size": 9}
        conn = sqlite3.connect(paths.database_file)
        conn.execute("UPDATE cards SET pictures = ? WHERE id = ?", (json.dumps([recorded]), card))
        conn.commit()
        conn.close()
        store = _open(paths)
        try:
            found = store.cards.get(card)
            assert found is not None and found.original_file is None
            (picture,) = found.pictures
            assert (picture.file, picture.kind, picture.name) == (
                recorded["file"],
                CardPictureKind.PORTRAIT,
                "",
            )
        finally:
            store.close()

    def test_step_16_leaves_a_story_played_before_it_with_no_state(self, tmp_path) -> None:
        # A version-15 database had no states: the step makes their table
        # and no row — a story played before has none until one is made.
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            story = store.stories.add("A")
            said = _say(store, story, "The keeper waits at the gate.")
        finally:
            store.close()
        _taken_back(paths, 15)
        store = _open(paths)
        try:
            assert store.states.get_latest(story, [said]) is None
            store.states.set(story, said, record={"setting": {"place": "the gate"}})
            made = store.states.get_latest(story, [said])
            assert made is not None and made.record == {"setting": {"place": "the gate"}}
            # the author's edits have their column there too
            assert made.overrides == {}
            assert store.states.set_overrides(said, {"setting": {"place": "the wall"}})
            edited = store.states.get(said)
            assert edited is not None and edited.overrides == {"setting": {"place": "the wall"}}
        finally:
            store.close()

    def test_step_17_admits_a_draw_line(self, tmp_path) -> None:
        # A version-16 database refused the kind; the step widens the kinds
        # its messages may be, every row kept.
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            story = store.stories.add("A")
            said = _say(store, story, "The keeper waits at the gate.")
        finally:
            store.close()
        _taken_back(paths, 16)
        conn = sqlite3.connect(paths.database_file)
        with pytest.raises(sqlite3.IntegrityError):
            _insert_kind(conn, "draw")  # version 16 refuses it — the CHECK is live
        conn.close()
        store = _open(paths)
        try:
            line = Message(role="user", kind="draw", body="/draw the gate")
            store.stories.append(story, line, after=said)
            assert [m.kind for m in store.stories.get_messages(story)] == ["dialogue", "draw"]
        finally:
            store.close()

    def test_step_17_leaves_a_story_played_before_it_with_no_illustration(self, tmp_path) -> None:
        # A version-16 database had no illustrations: the step makes their
        # table and no row — a story played before has no picture until one
        # is drawn.
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            story = store.stories.add("A")
            said = _say(store, story, "The keeper waits at the gate.")
        finally:
            store.close()
        _taken_back(paths, 16)
        store = _open(paths)
        try:
            assert store.illustrations.list(story) == []
            drawn = _illustrate(store, story, message_id=said)
            selected = store.illustrations.get_selected(story, message_id=said)
            assert selected is not None and selected.id == drawn
        finally:
            store.close()


class TestFilesFolder:
    """The folder beside the database: a turn's pictures on disk, sealed
    with the database's cipher, named by story, day and a short
    digest of the bytes, shared by a fork, swept when no message names them —
    the files are what running the app cannot show."""

    def test_a_picture_lands_sealed_beside_the_database(self, tmp_path) -> None:
        paths = _state(tmp_path)
        store = Store.open(paths.database_file, Cipher(FILES_KEY), backups_dir=paths.backups_dir)
        try:
            name = store.files.add_picture(FileType.STORY, 24, CAT, "image/jpeg", thumb=THUMB)
            # Readable in a listing: the kind, the story, the day, a short
            # digest of the bytes, the picture's own extension — and the
            # thumbnail beside it.
            assert re.fullmatch(r"pic-0024-\d{8}-[0-9a-f]{8}\.jpg", name)
            names = {path.name for path in _files(paths)}
            assert names == {name, name.removesuffix(".jpg") + "-thumb.jpg"}
            sealed = (paths.database_dir / "files" / name).read_bytes()
            assert CAT not in sealed
            assert store.files.get_picture(name) == (CAT, "image/jpeg")
            assert store.files.get_thumb(name) == THUMB
        finally:
            store.close()

    def test_under_provider_none_the_file_is_the_picture(self, tmp_path) -> None:
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            name = store.files.add_picture(FileType.STORY, 1, CAT, "image/jpeg")
            assert (paths.database_dir / "files" / name).read_bytes() == CAT
            assert store.files.get_thumb(name) is None  # none was given
        finally:
            store.close()

    def test_another_key_reads_the_folder_as_absent(self, tmp_path) -> None:
        paths = _state(tmp_path)
        store = Store.open(paths.database_file, Cipher(FILES_KEY), backups_dir=paths.backups_dir)
        try:
            name = store.files.add_picture(FileType.STORY, 1, CAT, "image/jpeg")
        finally:
            store.close()
        other = FileStore(paths.database_dir / "files", Cipher(FILES_OTHER_KEY))
        assert other.get_picture(name) is None

    def test_the_same_picture_twice_in_a_story_is_one_file(self, tmp_path) -> None:
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            first = store.files.add_picture(FileType.STORY, 1, CAT, "image/jpeg")
            assert store.files.add_picture(FileType.STORY, 1, CAT, "image/jpeg") == first
            assert len(_files(paths)) == 1
            # Another story's copy is its own file, under its own number.
            assert store.files.add_picture(FileType.STORY, 2, CAT, "image/jpeg") != first
            assert len(_files(paths)) == 2
        finally:
            store.close()

    def test_a_fork_shares_the_picture(self, tmp_path) -> None:
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            story = store.stories.add("Cats")
            picture = _attach(store, story, CAT)
            store.stories.append(
                story,
                Message(role="user", body="Look.", attachments=(picture,)),
                after=store.stories.get_head(story),
            )
            copy = store.stories.fork(story)
            (message,) = store.stories.get_messages(copy)
            assert message.attachments == (picture,)  # the origin's name, shared
            assert len(_files(paths)) == 1
        finally:
            store.close()

    def test_a_story_deleted_and_swept_takes_what_no_message_names(self, tmp_path) -> None:
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            story = store.stories.add("Cats")
            picture = _attach(store, story, CAT)
            store.stories.append(
                story,
                Message(role="user", body="Look.", attachments=(picture,)),
                after=store.stories.get_head(story),
            )
            copy = store.stories.fork(story)
            store.stories.delete(copy)
            assert store.sweep_files() == 0  # the original still names it
            store.stories.delete(story)
            assert store.sweep_files() == 1
            assert _files(paths) == []
        finally:
            store.close()

    def test_a_card_picture_is_named_by_the_card(self, tmp_path) -> None:
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            name = store.files.add_picture(FileType.CARD, 12, CAT, "image/jpeg")
            assert re.fullmatch(r"crd-0012-\d{8}-[0-9a-f]{8}\.jpg", name)
            # the same bytes for a story are a file of their own
            assert store.files.add_picture(FileType.STORY, 12, CAT, "image/jpeg") != name
        finally:
            store.close()

    def test_the_sweep_keeps_what_a_card_names_and_takes_it_with_the_card(self, tmp_path) -> None:
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            card = store.cards.add("Mira")
            name = store.files.add_picture(FileType.CARD, card, CAT, "image/jpeg", thumb=THUMB)
            store.cards.set_pictures(
                card, [CardPicture(file=name, width=2, height=2, size=len(CAT))]
            )
            assert store.sweep_files() == 0
            store.cards.delete(card)
            assert store.sweep_files() == 2  # the picture and its thumbnail
            assert _files(paths) == []
        finally:
            store.close()

    def test_a_card_file_kept_as_it_came_is_marked_and_never_served_as_a_picture(
        self, tmp_path
    ) -> None:
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            card = store.cards.add("Mira")
            # a PNG card file: the extension a picture's would take, marked
            name = store.files.add_file(FileType.CARD, card, CAT, "png")
            assert re.fullmatch(rf"crd-{card:04d}-\d{{8}}-[0-9a-f]{{8}}-orig\.png", name)
            assert store.files.get_file(name) == CAT
            assert store.files.get_picture(name) is None
            # the same bytes as a picture of the card are a file of their own
            picture = store.files.add_picture(FileType.CARD, card, CAT, "image/png")
            assert picture != name
            store.cards.set_original_file(card, name)
            assert store.sweep_files() == 1  # the picture no row names
            assert store.files.get_file(name) == CAT
            store.cards.delete(card)
            assert store.sweep_files() == 1
            assert _files(paths) == []
        finally:
            store.close()

    def test_a_card_picture_sent_to_a_story_outlives_the_card(self, tmp_path) -> None:
        # The card row carries the card's file by name, as a fork does a
        # turn's: the story keeps it after the card is gone.
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            card = store.cards.add("Mira")
            name = store.files.add_picture(FileType.CARD, card, CAT, "image/jpeg")
            portrait = CardPicture(file=name, width=2, height=2, size=len(CAT))
            store.cards.set_pictures(card, [portrait])
            story = store.stories.add("Cats")
            store.stories.append(
                story,
                Message(
                    role="user",
                    body="/card Mira",
                    kind="card",
                    attachments=(Attachment.of(portrait),),
                ),
                after=None,
            )
            store.cards.delete(card)
            assert store.sweep_files() == 0
            assert store.files.get_picture(name) == (CAT, "image/jpeg")
        finally:
            store.close()

    def test_an_abandoned_sibling_keeps_its_picture(self, tmp_path) -> None:
        # Undo moves the head and deletes nothing: the turn stays in the
        # tree, so its picture stays in the folder.
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            story = store.stories.add("Cats")
            picture = _attach(store, story, CAT)
            store.stories.append(
                story,
                Message(role="user", body="Look.", attachments=(picture,)),
                after=store.stories.get_head(story),
            )
            store.stories.set_head(story, None, expected_head=store.stories.get_head(story))
            assert store.sweep_files() == 0
            assert len(_files(paths)) == 1
        finally:
            store.close()

    def test_a_stray_temporary_is_swept(self, tmp_path) -> None:
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            story = store.stories.add("Cats")
            picture = _attach(store, story, CAT)
            store.stories.append(
                story,
                Message(role="user", body="Look.", attachments=(picture,)),
                after=store.stories.get_head(story),
            )
            (paths.database_dir / "files" / ".deadbeef.tmp").write_bytes(b"half")
            assert store.sweep_files() == 1
            assert [path.name for path in _files(paths)] == [picture.file]
        finally:
            store.close()

    def test_the_launch_sweeps_what_a_crash_left(self, server: ModelServer, tmp_path) -> None:
        # Convergent like a settings migration: a file the delete's crash
        # left behind goes on the next launch, and nothing else does.
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            story = store.stories.add("Cats")
            picture = _attach(store, story, CAT)
            store.stories.append(
                story,
                Message(role="user", body="Look.", attachments=(picture,)),
                after=store.stories.get_head(story),
            )
        finally:
            store.close()
        (paths.database_dir / "files" / "pic-0009-20260101-deadbeef.jpg").write_bytes(b"orphan")
        app = launch(paths.root, server)
        try:
            assert [path.name for path in _files(paths)] == [picture.file]
        finally:
            app.close()

    def test_a_photo_read_and_saved_lands_with_its_thumbnail(self, tmp_path) -> None:
        # The real photograph, through the real pipeline, into the folder:
        # the row's facts are the file's, and both files decode.
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            read = backend_files.read_picture(RawFile(CAT_PHOTO.read_bytes(), "cat.jpg"))
            picture = backend_files.save(store.files, FileType.STORY, read, 1, Attachment)
            assert picture.file.startswith("pic-0001-") and picture.file.endswith(".jpg")
            assert max(picture.width, picture.height) <= backend_files.WIRE_EDGE
            stored = store.files.get_picture(picture.file)
            assert stored is not None and len(stored[0]) == picture.size
            assert store.files.get_thumb(picture.file) is not None
            names = {path.name for path in _files(paths)}
            assert names == {picture.file, picture.file.removesuffix(".jpg") + "-thumb.jpg"}
        finally:
            store.close()

    def test_a_drawing_is_named_by_its_story(self, tmp_path) -> None:
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            name = store.files.add_picture(FileType.DRAWING, 7, CAT, "image/jpeg")
            assert re.fullmatch(r"drw-0007-\d{8}-[0-9a-f]{8}\.jpg", name)
            # the same bytes as a turn's picture are a file of their own
            assert store.files.add_picture(FileType.STORY, 7, CAT, "image/jpeg") != name
        finally:
            store.close()

    def test_the_sweep_keeps_a_drawing_and_what_it_sent_while_an_illustration_names_them(
        self, tmp_path
    ) -> None:
        paths = _state(tmp_path)
        store = _open(paths)
        try:
            story = store.stories.add("A")
            said = _say(store, story, "Look.")
            card = store.cards.add("Mira")
            portrait = store.files.add_picture(FileType.CARD, card, CAT, "image/jpeg")
            store.cards.set_pictures(
                card, [CardPicture(file=portrait, width=2, height=2, size=len(CAT))]
            )
            _illustrate(store, story, message_id=said, references=[portrait])
            store.cards.delete(card)
            # a redraw may send the card's portrait again: it stays
            assert store.sweep_files() == 0
            store.stories.delete(story)
            assert store.sweep_files() == 2  # the drawing and the portrait
            assert _files(paths) == []
        finally:
            store.close()


class TestIllustrations:
    """A story's illustrations (`store.illustrations`), each of one subject
    — a message, a character's portrait, a place by its name: one of a
    subject's selected — a new one as it lands, another once the reader
    steps to it, a neighbour once the selected one goes (the one before,
    else after) — what each was drawn from kept whole, the place's name
    and both texts sealed in an encrypted library; a portrait goes with
    its character; a fork copies those of the messages it copies, and the
    story's portraits and places, sharing their files."""

    def test_a_new_one_is_its_subjects_selected_one_the_one_before_no_longer(
        self, tmp_path
    ) -> None:
        store = _open(_state(tmp_path))
        try:
            story = store.stories.add("A")
            said = _say(store, story, "Look.")
            first = _illustrate(store, story, message_id=said)
            second = _illustrate(store, story, message_id=said, prompt="again")
            assert _selected(store, story) == {first: False, second: True}
            found = store.illustrations.get(second)
            assert found is not None and found.prompt_response == {"prompt": "again"}
        finally:
            store.close()

    def test_stepping_to_another_selects_it(self, tmp_path) -> None:
        store = _open(_state(tmp_path))
        try:
            story = store.stories.add("A")
            said = _say(store, story, "Look.")
            first = _illustrate(store, story, message_id=said)
            second = _illustrate(store, story, message_id=said)
            assert store.illustrations.set_selected(first)
            assert _selected(store, story) == {first: True, second: False}
            assert not store.illustrations.set_selected(999)
        finally:
            store.close()

    def test_the_selected_one_deleted_its_neighbour_before_else_after_is_selected(
        self, tmp_path
    ) -> None:
        store = _open(_state(tmp_path))
        try:
            story = store.stories.add("A")
            said = _say(store, story, "Look.")
            first, second, third = (_illustrate(store, story, message_id=said) for _ in range(3))
            store.illustrations.set_selected(second)
            assert store.illustrations.delete(second)
            assert _selected(store, story) == {first: True, third: False}
            assert store.illustrations.delete(first)
            assert _selected(store, story) == {third: True}
            assert not store.illustrations.delete(first)
        finally:
            store.close()

    def test_each_is_of_exactly_one_subject(self, tmp_path) -> None:
        store = _open(_state(tmp_path))
        try:
            story = store.stories.add("A")
            said = _say(store, story, "Look.")
            with pytest.raises(ValueError):
                _illustrate(store, story)
            with pytest.raises(ValueError):
                _illustrate(store, story, message_id=said, place_name="The Weir")
        finally:
            store.close()

    def test_a_places_pictures_are_kept_by_its_name_one_selected(self, tmp_path) -> None:
        store = _open(_state(tmp_path))
        try:
            story = store.stories.add("A")
            weir = _illustrate(store, story, place_name="The Weir")
            again = _illustrate(store, story, place_name="The Weir")
            mill = _illustrate(store, story, place_name="The Mill")
            assert _selected(store, story) == {weir: False, again: True, mill: True}
            selected = store.illustrations.get_selected(story, place_name="The Weir")
            assert selected is not None and selected.id == again
        finally:
            store.close()

    def test_an_encrypted_library_seals_the_place_and_both_texts(self, tmp_path) -> None:
        paths = _state(tmp_path)
        store = _sealed(paths)
        try:
            story = store.stories.add("A")
            _illustrate(store, story, place_name="The Secret Weir", prompt="a hidden mill")
            (found,) = store.illustrations.list(story)
            assert found.place_name == "The Secret Weir"
            assert found.prompt_response == {"prompt": "a hidden mill"}
        finally:
            store.close()
        raw = paths.database_file.read_bytes()
        assert b"Secret Weir" not in raw and b"hidden mill" not in raw

    def test_a_portrait_goes_with_its_character(self, tmp_path) -> None:
        store = _open(_state(tmp_path))
        try:
            story = store.stories.add("A")
            mara = store.characters.add(story, "Mara")
            _illustrate(store, story, character_id=mara)
            store.characters.delete(mara)
            assert store.illustrations.list(story) == []
        finally:
            store.close()

    def test_a_merged_character_hands_its_portraits_over(self, tmp_path) -> None:
        store = _open(_state(tmp_path))
        try:
            story = store.stories.add("A")
            mara = store.characters.add(story, "Mara")
            stranger = store.characters.add(story, "The stranger")
            kept = _illustrate(store, story, character_id=mara)
            handed = _illustrate(store, story, character_id=stranger)
            store.characters.merge(story, stranger, mara)
            assert {i.id: i.character_id for i in store.illustrations.list(story)} == {
                kept: mara,
                handed: mara,
            }
            # the target's own stays the one selected
            selected = store.illustrations.get_selected(story, character_id=mara)
            assert selected is not None and selected.id == kept
        finally:
            store.close()

    def test_a_fork_copies_those_of_its_messages_and_the_storys_own_sharing_files(
        self, tmp_path
    ) -> None:
        store = _open(_state(tmp_path))
        try:
            story = store.stories.add("A")
            first = _say(store, story, "Look.")
            second = _say(store, story, "Look again.")
            _illustrate(store, story, message_id=first, prompt="first")
            _illustrate(store, story, message_id=second, prompt="second")
            _illustrate(store, story, place_name="The Weir", prompt="weir")
            copy = store.stories.fork(story, from_message_id=first)
            copied = store.illustrations.list(copy)
            assert sorted(i.prompt_response["prompt"] for i in copied) == ["first", "weir"]
            originals = {i.prompt_response["prompt"]: i for i in store.illustrations.list(story)}
            for each in copied:
                original = originals[each.prompt_response["prompt"]]
                assert each.picture.file == original.picture.file and each.selected
            # the copy's message picture stands at the copy's own message
            (pictured,) = (i for i in copied if i.message_id is not None)
            assert pictured.message_id in store.stories.get_messages_ids(copy)
        finally:
            store.close()


class TestConfigMigration:
    def test_a_first_run_writes_both_config_files(self, tmp_path) -> None:
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        # The sealing key as a file — first run now migrates too, and a
        # real autoconfigured key must never reach the OS keychain here.
        paths.config_key_file.write_bytes(secrets.token_bytes(32))
        _cfg, providers = load_config(paths)
        assert "[providers." not in paths.config_file.read_text(encoding="utf-8")
        rendered = paths.providers_file.read_text(encoding="utf-8")
        for section in (
            "[llamacpp]",
            "[koboldcpp]",
            "[ollama]",
            "[omlx]",
            "[lmstudio]",
            "[comfyui]",
            "[sdwebui]",
        ):
            assert section in rendered
        # the local engines, the drawing ones among them
        assert set(providers) == {
            "llamacpp",
            "koboldcpp",
            "ollama",
            "omlx",
            "lmstudio",
            "comfyui",
            "sdwebui",
        }

    def test_a_first_run_writes_the_integrations_file_too(self, tmp_path) -> None:
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        paths.config_key_file.write_bytes(secrets.token_bytes(32))
        load_config(paths)
        # every configurable integration's section with no key: web
        # search's, one key and no engine named
        assert tomllib.loads(paths.integrations_file.read_text(encoding="utf-8")) == {
            "web_search": {"api_key": ""},
        }

    def test_a_missing_integration_section_is_founded_and_a_plain_key_sealed(
        self, tmp_path
    ) -> None:
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        paths.config_key_file.write_bytes(secrets.token_bytes(32))
        paths.config_file.write_text("[settings]\nshow_banner = false\n", encoding="utf-8")
        paths.integrations_file.write_text(
            '[proxy]\nurl = "https://x.test/api"\napi_key = "plain-k"\n', encoding="utf-8"
        )
        load_config(paths)
        raw = paths.integrations_file.read_text(encoding="utf-8")
        assert "plain-k" not in raw
        file = tomllib.loads(raw)
        assert file["web_search"] == {"api_key": ""}
        assert _unsealed(paths, file["proxy"]["api_key"]) == "plain-k"

    def test_a_catalog_whose_key_the_shell_carries_is_founded_at_launch(
        self, tmp_path, monkeypatch
    ) -> None:
        # Setting the variable is the deliberate act that adds a cloud
        # provider: its section lands with the fixed url and no key —
        # the key is read at request time, never written — complete with
        # the prompt_cache row in the same launch. A later launch that
        # finds a variable founds the section then.
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        paths.config_key_file.write_bytes(secrets.token_bytes(32))
        _cfg, providers = load_config(paths)
        assert "openrouter" not in providers and "nanogpt" not in providers
        monkeypatch.setenv("OPENROUTER_API_KEY", "from-env")
        _cfg, providers = load_config(paths)
        assert providers["openrouter"].url == "https://openrouter.ai/api/v1"
        assert providers["openrouter"].api_key == ""
        rendered = paths.providers_file.read_text(encoding="utf-8")
        assert "from-env" not in rendered
        assert rendered.index("[openrouter]") < rendered.index("prompt_cache")
        assert "[nanogpt]" not in rendered

    def test_a_locale_encoded_config_from_windows_0_3_0_heals_to_utf8(
        self, server: ModelServer, tmp_path
    ) -> None:
        """0.3.0's writer passed no encoding, so a native-Windows state
        carries the ANSI codepage — cp1252, where "…" is one byte no
        strict UTF-8 reader accepts. The launch must read such a file
        rather than die, and the migration re-encodes it for good, the
        pre-edit file backed up like any other change."""
        app = launch(tmp_path / "state", server)
        app.close()
        config_file = app.paths.config_file
        text = config_file.read_text(encoding="utf-8") + "# …my note\n"
        config_file.write_bytes(text.replace("\n", "\r\n").encode("cp1252"))
        with pytest.raises(UnicodeDecodeError):
            config_file.read_text(encoding="utf-8")  # the legacy byte is really there

        load_config(app.paths)
        healed = config_file.read_bytes()
        assert b"\r" not in healed  # LF on every platform, or Windows re-mangles
        assert "# …my note" in healed.decode("utf-8")  # the user's line, re-encoded
        assert list(app.paths.config_backups_dir.glob("config-*.toml"))
        # And it CONVERGES: the next launch finds nothing left to heal.
        load_config(app.paths)
        assert config_file.read_bytes() == healed

    def test_an_old_config_gains_the_new_section_and_a_backup(
        self, server: ModelServer, tmp_path
    ) -> None:
        """A config from an older build passes through the launch's
        `load_config` and comes out in the current shape — surgically,
        the user's own lines intact — with the pre-migration file waiting
        in configs/backups/."""
        app = launch(tmp_path / "state", server)
        app.close()
        config_file = app.paths.config_file
        old = "\n".join(
            line
            for line in config_file.read_text(encoding="utf-8").splitlines()
            if not line.startswith(("[terminal]", "dialogue_color =", "dialogue_bold ="))
        )
        config_file.write_text(old + "\n# my note\n", encoding="utf-8")

        cfg, _providers = load_config(app.paths)
        migrated = config_file.read_text(encoding="utf-8")
        assert "[terminal]" in migrated
        assert 'dialogue_color = "auto"' in migrated
        # Anchored below [settings], where a fresh config renders it.
        index = migrated.index
        assert index("[settings]") < index("[terminal]") < index("[context]")
        assert "# my note" in migrated  # the user's own line survived
        assert cfg.dialogue_color == "auto"
        backups = list(app.paths.config_backups_dir.iterdir())
        assert len(backups) == 1
        assert "[terminal]" not in backups[0].read_text(encoding="utf-8")

    def test_an_old_terminal_section_gains_the_states_tab_row_off(
        self, server: ModelServer, tmp_path
    ) -> None:
        """0.11.0 hides the dossier's States tab until asked: a config from
        before comes out with the row under `show_thinking`, off, a hand's
        `true` read as on, and a second launch changes nothing."""
        app = launch(tmp_path / "state", server)
        app.close()
        config_file = app.paths.config_file
        old = "\n".join(
            line
            for line in config_file.read_text(encoding="utf-8").splitlines()
            if not line.startswith("show_states_tab")
        )
        config_file.write_text(old + "\n", encoding="utf-8")

        cfg, _providers = load_config(app.paths)
        migrated = config_file.read_text(encoding="utf-8")
        rows = [line.split(" ")[0] for line in migrated.splitlines()]
        assert rows.index("show_states_tab") == rows.index("show_thinking") + 1
        assert cfg.show_states_tab is False
        load_config(app.paths)
        assert config_file.read_text(encoding="utf-8") == migrated
        config_file.write_text(
            migrated.replace("show_states_tab = false", "show_states_tab = true"), encoding="utf-8"
        )
        app = launch(tmp_path / "state", server)
        try:
            assert app.api.settings.terminal.get().show_states_tab is True
        finally:
            app.close()

    def test_an_old_config_gains_the_logs_section_below_database(
        self, server: ModelServer, tmp_path
    ) -> None:
        app = launch(tmp_path / "state", server)
        app.close()
        config_file = app.paths.config_file
        old = "\n".join(
            line
            for line in config_file.read_text(encoding="utf-8").splitlines()
            if not line.startswith(("[logs]", "days ="))
        )
        config_file.write_text(old + "\n", encoding="utf-8")

        cfg, _providers = load_config(app.paths)
        migrated = config_file.read_text(encoding="utf-8")
        index = migrated.index
        assert index("[database]") < index("[logs]") < index("[encryption]")
        assert cfg.log_days == 7

    def test_an_old_context_section_gains_the_max_context_row(
        self, server: ModelServer, tmp_path
    ) -> None:
        """A config.toml from before the context budget comes out of the
        launch with `max_context` spelled in its [context] section — how
        an upgrader learns the setting exists — and a second launch
        changes nothing."""
        app = launch(tmp_path / "state", server)
        app.close()
        config_file = app.paths.config_file
        old = "\n".join(
            line
            for line in config_file.read_text(encoding="utf-8").splitlines()
            if not line.startswith("max_context")
        )
        config_file.write_text(old + "\n", encoding="utf-8")

        cfg, _providers = load_config(app.paths)
        migrated = config_file.read_text(encoding="utf-8")
        assert "max_context = 0" in migrated
        assert "0 = the model's own max context" in migrated  # the comment rides it
        assert migrated.index("[context]") < migrated.index("max_context")
        assert cfg.context_limit == 0
        backups = sorted(app.paths.config_backups_dir.iterdir())
        load_config(app.paths)
        assert config_file.read_text(encoding="utf-8") == migrated
        assert sorted(app.paths.config_backups_dir.iterdir()) == backups

    def test_tail_messages_renames_to_min_tail_and_keeps_its_value(
        self, server: ModelServer, tmp_path
    ) -> None:
        """A config.toml still spelling `tail_messages` comes out of the
        launch with the key renamed in place — the user's own value
        carried over, the new comment riding it, the old key gone."""
        app = launch(tmp_path / "state", server)
        app.close()
        config_file = app.paths.config_file
        old = "\n".join(
            "tail_messages = 77" if line.startswith("min_tail_messages") else line
            for line in config_file.read_text(encoding="utf-8").splitlines()
        )
        assert "tail_messages = 77" in old
        config_file.write_text(old + "\n", encoding="utf-8")

        cfg, _providers = load_config(app.paths)
        migrated = config_file.read_text(encoding="utf-8")
        assert "min_tail_messages = 77" in migrated
        assert "tail_messages = 77\n" not in migrated  # the old spelling is gone
        assert "at least this many recent messages" in migrated  # the comment rides it
        assert cfg.min_tail_messages == 77
        load_config(app.paths)  # converged: a second launch changes nothing
        assert config_file.read_text(encoding="utf-8") == migrated

    def test_an_old_openrouter_section_gains_the_prompt_cache_row(
        self, server: ModelServer, tmp_path
    ) -> None:
        """A providers.toml from before prompt caching comes out of the
        launch with the key spelled in its [openrouter] section — once,
        with its comment, and only there: how an upgrader learns the
        setting exists. A value the user already set is never touched,
        and a file with no such section is not edited at all."""
        root = tmp_path / "state"
        set_config_provider(root, server, name="openrouter")
        paths = Paths.resolve(root)
        # The pre-upgrade shape: the section without the key.
        old = "\n".join(
            line
            for line in paths.providers_file.read_text(encoding="utf-8").splitlines()
            if not line.startswith("prompt_cache")
        )
        paths.providers_file.write_text(old + "\n", encoding="utf-8")

        load_config(paths)
        migrated = paths.providers_file.read_text(encoding="utf-8")
        assert 'prompt_cache = "5m"' in migrated
        assert migrated.count("prompt_cache") == 1  # [openrouter] alone
        assert "1h suits slow-paced play" in migrated  # the comment rides it
        # Anchored inside the section, not appended to the file.
        assert migrated.index("[openrouter]") < migrated.index("prompt_cache")

        # Converged: a second launch changes nothing and takes no backup.
        backups = sorted(paths.config_backups_dir.iterdir())
        load_config(paths)
        assert paths.providers_file.read_text(encoding="utf-8") == migrated
        assert sorted(paths.config_backups_dir.iterdir()) == backups

    def test_a_set_prompt_cache_value_survives_the_migration(
        self, server: ModelServer, tmp_path
    ) -> None:
        root = tmp_path / "state"
        set_config_provider(root, server, name="openrouter", prompt_cache="off")
        paths = Paths.resolve(root)
        load_config(paths)
        assert 'prompt_cache = "off"' in paths.providers_file.read_text(encoding="utf-8")

    def test_a_stale_prompt_template_follows_the_built_in(
        self, server: ModelServer, tmp_path
    ) -> None:
        """A prompts.toml still holding a previous release's exact template
        follows the new built-in at the next launch — the user's own lines
        riding along untouched, the pre-migration file waiting in
        configs/backups/. An edited template would not match and never
        moves (the pure cases in tests/prompts/migrations)."""
        app = launch(tmp_path / "state", server)
        app.close()
        prompts_file = app.paths.prompts_file
        stub = prompts_file.read_text(encoding="utf-8")
        stale = stub.replace(
            toml_string(prompts_mod.DEFAULTS["extract_prompt"]),
            toml_string(PAST[("extract_prompt", "0.2.2")]),
        )
        assert stale != stub  # the stub really held the current built-in
        prompts_file.write_text(stale + "# my note\n", encoding="utf-8")

        load_config(app.paths)
        migrated = prompts_file.read_text(encoding="utf-8")
        assert tomllib.loads(migrated)["extract_prompt"] == prompts_mod.DEFAULTS["extract_prompt"]
        assert "# my note" in migrated
        assert any(p.name.startswith("prompts-") for p in app.paths.config_backups_dir.iterdir())

    def test_the_card_template_that_left_its_block_open_follows_the_built_in(
        self, server: ModelServer, tmp_path
    ) -> None:
        app = launch(tmp_path / "state", server)
        app.close()
        prompts_file = app.paths.prompts_file
        stub = prompts_file.read_text(encoding="utf-8")
        stale = stub.replace(
            toml_string(prompts_mod.DEFAULTS["card_framing"]),
            toml_string(PAST[("card_framing", "0.7.0")]),
        )
        assert stale != stub
        prompts_file.write_text(stale, encoding="utf-8")
        load_config(app.paths)
        migrated = tomllib.loads(prompts_file.read_text(encoding="utf-8"))
        assert migrated["card_framing"] == prompts_mod.DEFAULTS["card_framing"]

    def test_a_template_in_single_braces_moves_to_the_double_and_plays(
        self, server: ModelServer, tmp_path
    ) -> None:
        """A template edited before 0.11.0, its names in single braces, has
        them moved to the double at the launch, and plays as it did."""
        paths = Paths.resolve(tmp_path / "state")
        paths.prompts_file.parent.mkdir(parents=True, exist_ok=True)
        paths.prompts_file.write_text(
            'me_framing = "<<{name} speaks>>\\n{body}"\n', encoding="utf-8"
        )
        app = launch(tmp_path / "state", server)
        try:
            migrated = tomllib.loads(app.paths.prompts_file.read_text(encoding="utf-8"))
            assert migrated["me_framing"] == "<<{{name}} speaks>>\n{{body}}"
            app.play("/me Elara: I bow.")
            turn = scripted.chat_request(server, "I bow.")
            assert scripted.content_text(turn["messages"][-1]) == "<<Elara speaks>>\nI bow."
        finally:
            app.close()

    def test_a_malformed_template_is_said_at_the_launch_and_passed_over(
        self, server: ModelServer, tmp_path
    ) -> None:
        """A template that is not well formed is said at the launch and the
        built-in plays instead; one reading a name nothing fills is said,
        and plays with the name empty."""
        paths = Paths.resolve(tmp_path / "state")
        paths.prompts_file.parent.mkdir(parents=True, exist_ok=True)
        paths.prompts_file.write_text(
            'me_framing = "{{#if name}}<<{{name}}>>\\n{{body}}"\n'
            'you_framing = "<<play {{name}}{{mood}}>>"\n',
            encoding="utf-8",
        )
        app = launch(tmp_path / "state", server)
        try:
            notices = app.api.app.get().launch_facts.notices
            assert any("me_framing" in notice for notice in notices)
            assert any("you_framing" in notice and "mood" in notice for notice in notices)
            app.play("/me Elara: I bow.")
            sent = scripted.content_text(scripted.chat_request(server, "I bow.")["messages"][-1])
            assert "<<" not in sent and sent.endswith("I bow.")
            app.play("/you Elara")
            played = [scripted.content_text(m) for m in server.requests[-1]["messages"]]
            assert "<<play Elara>>" in played
        finally:
            app.close()

    def test_a_supervisor_prompt_without_its_rules_or_its_split_mark_is_said_and_passed_over(
        self, server: ModelServer, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A template must include the partial its built-in includes, and
        hold a split mark where its built-in holds one: one writing its
        messages as a plain tag would put no message in the request."""
        monkeypatch.setattr(story_agents, "_SUPERVISOR_DELAY", 0.05)
        paths = Paths.resolve(tmp_path / "state")
        paths.prompts_file.parent.mkdir(parents=True, exist_ok=True)
        paths.prompts_file.write_text(
            "supervisor_full_prompt = '''ASK {{current_state}} {{*new_messages}}'''\n"
            "supervisor_short_prompt = '''ASK {{current_state}} {{new_messages}}\n"
            "{{> supervisor_rules}}'''\n",
            encoding="utf-8",
        )
        app = launch(tmp_path / "state", server)
        try:
            notices = app.api.app.get().launch_facts.notices
            full = [notice for notice in notices if "supervisor_full_prompt" in notice]
            short = [notice for notice in notices if "supervisor_short_prompt" in notice]
            assert len(full) == 1 and "{{> supervisor_rules}}" in full[0]
            assert len(short) == 1 and "{{*new_messages}}" in short[0]
            # passed over: the review (of the last messages, on this
            # engine) asks as the built-in does, its line a turn of its own
            app.play("I push the door.")
            _wait(lambda: len(server.requests) == 2)
            review = server.requests[-1]["messages"]
            assert not any(scripted.content_text(m).startswith("ASK") for m in review)
            assert any(scripted.content_text(m).endswith("I push the door.") for m in review)
        finally:
            app.close()

    def test_a_supervisor_prompt_edited_under_its_old_key_is_read_under_its_new_one(
        self, server: ModelServer, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """0.12.0 named the prompt of a review of the last messages as its
        way of reading is: a reader's edit under the old key carries over."""
        monkeypatch.setattr(story_agents, "_SUPERVISOR_DELAY", 0.05)
        paths = Paths.resolve(tmp_path / "state")
        paths.prompts_file.parent.mkdir(parents=True, exist_ok=True)
        paths.prompts_file.write_text(
            "supervisor_tail_prompt = '''MINE {{current_state}}\n{{*new_messages}}\n"
            "{{> supervisor_rules}}'''\n",
            encoding="utf-8",
        )
        app = launch(tmp_path / "state", server)
        try:
            assert not app.api.app.get().launch_facts.notices
            moved = tomllib.loads(paths.prompts_file.read_text(encoding="utf-8"))
            assert list(moved) == ["supervisor_short_prompt"]
            # the review of the last messages, on this engine, asks with it
            app.play("I push the door.")
            _wait(lambda: len(server.requests) == 2)
            review = server.requests[-1]["messages"]
            assert any(scripted.content_text(m).startswith("MINE") for m in review)
        finally:
            app.close()

    def test_a_partial_of_the_files_is_read_in_every_template_including_it(
        self, server: ModelServer, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(story_agents, "_SUPERVISOR_DELAY", 0.05)
        paths = Paths.resolve(tmp_path / "state")
        paths.prompts_file.parent.mkdir(parents=True, exist_ok=True)
        paths.prompts_file.write_text(
            "supervisor_rules_partial = '''MY RULES {{#each clarifications}}{{/each}}"
            "{{response_json}}'''\n",
            encoding="utf-8",
        )
        app = launch(tmp_path / "state", server)
        try:
            assert not app.api.app.get().launch_facts.notices
            app.play("I push the door.")
            _wait(lambda: len(server.requests) == 2)
            review = server.requests[-1]["messages"]
            assert any("MY RULES" in scripted.content_text(m) for m in review)
        finally:
            app.close()

    def test_a_current_config_is_left_untouched(self, server: ModelServer, tmp_path) -> None:
        app = launch(tmp_path / "state", server)
        app.close()
        before = app.paths.config_file.read_text(encoding="utf-8")
        load_config(app.paths)
        assert app.paths.config_file.read_text(encoding="utf-8") == before
        assert not app.paths.config_backups_dir.exists()

    def test_a_missing_providers_file_is_refounded(self, tmp_path) -> None:
        """A crash between the first-run writes — or a hand deletion —
        heals: the file is founded and the known backends ensured."""
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        paths.config_key_file.write_bytes(secrets.token_bytes(32))
        paths.config_file.write_text("[settings]\nshow_banner = false\n", encoding="utf-8")
        _cfg, providers = load_config(paths)
        assert paths.providers_file.exists()
        # the local engines, the drawing ones among them
        assert set(providers) == {
            "llamacpp",
            "koboldcpp",
            "ollama",
            "omlx",
            "lmstudio",
            "comfyui",
            "sdwebui",
        }

    @pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX mode bits")
    def test_backups_are_private(self, tmp_path) -> None:
        """Every backup is born 0600 in a 0700 dir — a pre-seal copy may
        hold a plain api key."""
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        paths.providers_file.write_text('[a]\nurl = "x"\napi_key = ""\n', encoding="utf-8")
        assert surgery.update_providers(
            paths.providers_file,
            paths.config_backups_dir,
            [surgery.set_key("a", "url", 'url = "y"')],
        )
        stamp = datetime.now().astimezone().strftime("%Y%m%d")
        backup = paths.config_backups_dir / f"providers-{stamp}.toml"
        assert (backup.stat().st_mode & 0o777) == 0o600
        assert (backup.parent.stat().st_mode & 0o777) == 0o700

    def test_an_old_configs_providers_move_into_their_own_file(self, tmp_path) -> None:
        """The cross-file migration: [providers.*] sections leave for
        providers.toml — as they are, headers unprefixed, the retired
        thinking knob and the plain api key cleaned up at their new
        home — and reruns converge on the same state."""
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        paths.config_key_file.write_bytes(secrets.token_bytes(32))
        paths.config_file.write_text(
            "# the box in the closet\n"
            "[providers.mine]\n"
            'url = "http://localhost:9/v1"\n'
            'api_key = "plain-secret"\n'
            "supports_thinking = true\n"
            "\n"
            "[settings]\n"
            "show_banner = false\n",
            encoding="utf-8",
        )
        _cfg, providers = load_config(paths)
        assert providers["mine"].url == "http://localhost:9/v1"
        assert _unsealed(paths, providers["mine"].api_key) == "plain-secret"
        moved = paths.providers_file.read_text(encoding="utf-8")
        assert "# the box in the closet\n[mine]\n" in moved
        assert "supports_thinking" not in moved
        assert "plain-secret" not in moved  # sealed on the way over
        # The backends this old config never knew arrived alongside.
        assert "[llamacpp]" in moved
        assert "[lmstudio]" in moved
        conf = paths.config_file.read_text(encoding="utf-8")
        assert "[providers.mine]" not in conf
        assert "show_banner = false" in conf
        # The pre-move config waits in backups; a second launch moves
        # nothing and loads the same providers.
        assert any(p.name.startswith("config-") for p in paths.config_backups_dir.iterdir())
        _again, providers2 = load_config(paths)
        assert providers2["mine"].api_key == providers["mine"].api_key

    def test_a_half_done_move_heals_on_the_next_launch(self, tmp_path) -> None:
        """A crash between the move's two writes leaves the section in
        both files; the next launch drops the config copy — the new home
        wins — and converges."""
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        paths.config_key_file.write_bytes(secrets.token_bytes(32))
        paths.providers_file.write_text(
            '[mine]\nurl = "http://localhost:9/v1"\napi_key = ""\n', encoding="utf-8"
        )
        paths.config_file.write_text(
            '[providers.mine]\nurl = "http://old:9/v1"\n\n[settings]\nshow_banner = false\n',
            encoding="utf-8",
        )
        _cfg, providers = load_config(paths)
        assert "[providers.mine]" not in paths.config_file.read_text(encoding="utf-8")
        assert providers["mine"].url == "http://localhost:9/v1"  # the new home won

    def test_the_models_an_older_state_file_names_move_under_their_roles(self, tmp_path) -> None:
        """0.10.0 keeps each model under its role in `[models]`: the old
        `model` and `extraction_model` keys move there and go — beside a
        level from before 0.5.0, which still lands in the model's entry —
        and the next launch changes nothing."""
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        paths.config_key_file.write_bytes(secrets.token_bytes(32))
        paths.config_file.write_text("[settings]\nshow_banner = false\n", encoding="utf-8")
        paths.state_file.write_text(
            'model = "generic/test-model"\nextraction_model = "generic/extract-model"\n'
            'story = 3\nthink = "high"\n\n[models]\ndictation = "generic/whisper"\n',
            encoding="utf-8",
        )
        load_config(paths)
        raw = tomllib.loads(paths.state_file.read_text(encoding="utf-8"))
        assert "model" not in raw and "extraction_model" not in raw
        assert raw["models"] == {
            "writing": "generic/test-model",
            "extraction": "generic/extract-model",
            "dictation": "generic/whisper",
            "decision": "",
            "illustration": "",
            "portraits": "",
        }
        assert raw["story"] == 3 and "think" not in raw
        entries = tomllib.loads(paths.models_file.read_text(encoding="utf-8"))
        assert entries["test-model"]["think"] == "high"
        settled = paths.state_file.read_text(encoding="utf-8")
        load_config(paths)
        assert paths.state_file.read_text(encoding="utf-8") == settled

    def test_a_role_the_state_file_already_sets_stands_over_its_old_key(self, tmp_path) -> None:
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        paths.config_key_file.write_bytes(secrets.token_bytes(32))
        paths.config_file.write_text("[settings]\nshow_banner = false\n", encoding="utf-8")
        paths.state_file.write_text(
            'model = "generic/old-model"\n\n[models]\nwriting = "generic/hand-edit"\n',
            encoding="utf-8",
        )
        load_config(paths)
        raw = tomllib.loads(paths.state_file.read_text(encoding="utf-8"))
        assert "model" not in raw
        assert raw["models"]["writing"] == "generic/hand-edit"

    def test_a_hand_typed_plain_key_seals_at_the_next_launch(self, tmp_path) -> None:
        paths = Paths.resolve(tmp_path / "state")
        paths.ensure_tree()
        paths.config_key_file.write_bytes(secrets.token_bytes(32))
        paths.config_file.write_text("[settings]\nshow_banner = false\n", encoding="utf-8")
        paths.providers_file.write_text(
            '[mine]\nurl = "http://localhost:9/v1"\napi_key = "pasted-plain"\n', encoding="utf-8"
        )
        _cfg, providers = load_config(paths)
        assert "pasted-plain" not in paths.providers_file.read_text(encoding="utf-8")
        assert _unsealed(paths, providers["mine"].api_key) == "pasted-plain"


class TestFirstLaunch:
    """The install experience, end to end: a fresh database seeds the
    sample stories, the user lands in the first of them by name — with
    or without a reachable model — and every model-facing door explains
    itself until /model."""

    def test_a_fresh_database_seeds_the_samples_and_lands_first(self, server, tmp_path) -> None:
        # The first launch over a new database imports every shipped
        # story — native imports, zero model calls — and the user is in
        # the middle of the first by name, memory and all; the rest wait
        # in /stories.
        set_config(tmp_path / "state", seed_sample=True)
        app = launch(tmp_path / "state", server)
        try:
            assert app.server.requests == []  # seeding never calls a model
            story_id = app.story_id
            assert story_id is not None
            story = app.store.stories.get(story_id)
            assert story.title == "The River That Forgot Its Name"
            assert len(app.messages) == 21
            assert app.messages[0].kind == "chapter"  # told in chapters from its first row
            # The sample's pictures, shipped in the samples' images, landed
            # on the message they are named for, through the app's own
            # intake: the files and their thumbnails are in the folder.
            pictured = app.messages[14]
            assert pictured.role == "user" and len(pictured.attachments) == 2
            for picture in pictured.attachments:
                assert app.store.files.get_picture(picture.file) is not None
                assert app.store.files.get_thumb(picture.file) is not None
                assert picture.width <= 1568 and picture.height <= 1568
            assert all(not m.attachments for i, m in enumerate(app.messages) if i != 14)
            # Its last reply carries the guide's marker and the illustrations
            # its manifest names, in order, each with its prompt — the first
            # the one shown — the pictures taken in as drawings are.
            last = app.messages[-1]
            assert last.role == "assistant" and "[[guide]]" in last.body
            shown = app.api.stories.messages.get(story_id, last.id).illustrations
            assert len(shown) == 3 and [each.selected for each in shown] == [True, False, False]
            assert all(each.prompt and each.caption for each in shown)
            for each in shown:
                assert app.store.files.get_picture(each.picture.file) is not None
            ids = app.store.stories.get_messages_ids(story_id)
            assert len(app.store.scenes.get_current(story_id, ids)) == 2
            assert [c.name for c in app.store.characters.list(story_id)] == ["Maren", "Tallis"]
            # The samples ship their whole memory: every scene arrives
            # with its own story-so-far, nothing left for a first pass
            # (and no model on a fresh install) to rebuild.
            assert all(s.history for s in app.store.scenes.get_current(story_id, ids))
            # No sample lands with a tool switched on.
            assert "questions" not in [s.name for s in story.settings if s.enabled]
            # Each sample lands with its supervisor's trackers and the
            # states it made, so the story state shows with no model asked.
            supervisor = next(s for s in story.settings if s.name == "supervisor")
            assert supervisor.values["world_trackers"] and supervisor.values["character_trackers"]
            assert app.api.stories.state.get(story_id).record
            # The second sample landed whole: the long play, memory and all.
            others = [s for s in app.store.stories.list() if s.id != story_id]
            assert [s.title for s in others] == ["The Vermilion Tour"]
            tour = app.store.stories.get(others[0].id)
            assert "questions" not in [s.name for s in tour.settings if s.enabled]
            assert app.api.stories.state.get(others[0].id).record
            # Every state a sample ships lands at the message it names, its
            # record as shipped; and the story's supervisor tracks the very
            # items those records hold.
            samples = Path(backend_launch.__file__).parent / "_samples"
            for stem, landed_id in (("river", story_id), ("tour", others[0].id)):
                shipped = json.loads((samples / f"{stem}.json").read_text(encoding="utf-8"))
                chain = [m for m in app.store.stories.get_messages(landed_id) if m.role != "tool"]
                for row in shipped:
                    state = app.store.states.get(chain[row["message"] - 1].id)
                    assert state is not None and state.record == row["record"]
                setting = app.api.stories.settings.get(landed_id, "supervisor")
                listed = next(v.value for v in setting.values if v.name == "world_trackers")
                held = set(shipped[-1]["record"]["world"])
                assert {item.strip() for item in listed.split(",")} == held
            tour_ids = app.store.stories.get_messages_ids(others[0].id)
            assert len(tour_ids) == 323
            assert app.store.messages.get(tour_ids[0]).kind == "chapter"
            tour_scenes = app.store.scenes.get_current(others[0].id, tour_ids)
            assert len(tour_scenes) == 15
            assert all(s.history for s in tour_scenes)
        finally:
            app.close()
        # Remembered: a relaunch resumes the landing and does NOT seed again.
        relaunched = launch(tmp_path / "state", server)
        try:
            assert relaunched.story_id == story_id
            assert len(relaunched.store.stories.list()) == 2
        finally:
            relaunched.close()

    def test_the_samples_characters_are_kept_in_all_characters(self, server, tmp_path) -> None:
        # The samples' manifest names their main characters: each a card
        # made from its story's character and linked to it, the fields its
        # row gives set and its portrait added; the rest stay unlinked, for
        # a first look at linking one.
        set_config(tmp_path / "state", seed_sample=True)
        app = launch(tmp_path / "state", server)
        try:
            manifest = tomllib.loads(
                (Path(backend_launch.__file__).parent / "_samples" / "cards.toml").read_text(
                    encoding="utf-8"
                )
            )
            named = {row["name"]: row["tagline"] for row in manifest["card"]}
            cards = app.api.cards.list()
            assert {card.name: card.tagline for card in cards} == named
            assert all(card.story_count == 1 for card in cards)
            rows = {row["name"]: row for row in manifest["card"]}
            for card in cards:
                whole = app.api.cards.get(card.id)
                (linked,) = whole.stories
                assert linked.name == card.name
                assert whole.description  # the row's, else the story's own
                row = rows[card.name]
                for key in ("description", "personality", "scenario", "greeting"):
                    if key in row:
                        assert getattr(whole, key) == row[key]
                if "examples" in row:
                    assert whole.examples == tuple(row["examples"])
                # its portrait, where the row names one, through the intake
                assert len(whole.pictures) == (1 if "picture" in row else 0)
                for picture in whole.pictures:
                    assert app.store.files.get_picture(picture.file) is not None
            unlinked = app.api.cards.unlinked.list()
            assert unlinked and not {row.name for row in unlinked} & set(named)
            assert app.server.requests == []  # still no model called
        finally:
            app.close()

    def test_a_declined_launch_picker_opens_the_app_anyway(self, server, tmp_path) -> None:
        # Esc in the launch picker is not a cancel: the app opens
        # model-less — the same state /model's Esc leaves behind.
        app = launch(tmp_path / "state", server, spec=None)
        try:
            assert app.api.app.get().model is None
        finally:
            app.close()

    def test_no_models_still_opens_into_the_sample(self, server, tmp_path, capsys) -> None:
        # Nothing reachable: the app opens without a model, the sample
        # is there to explore, and a turn is kept as story but explains
        # why nothing streams.
        set_config(tmp_path / "state", seed_sample=True)
        app = launch(tmp_path / "state", server, spec="")
        try:
            assert app.api.app.get().model is None
            story = app.store.stories.get(app.story_id)
            assert story.title == "The River That Forgot Its Name"
            capsys.readouterr()
            app.play("Hello? Is someone there?")
            assert "No model selected" in capsys.readouterr().out
            assert app.server.requests == []
            assert len(app.messages) == 22  # the turn is story, kept
        finally:
            app.close()

    def test_a_model_picked_later_revives_the_app(self, server, tmp_path, capsys) -> None:
        set_config(tmp_path / "state", seed_sample=True)
        app = launch(tmp_path / "state", server, spec="")
        try:
            app.play("/model generic/test-model")
            assert f"Switched to {BOLD}generic/test-model{RESET}." in capsys.readouterr().out
            app.play("I climb toward the voice.")
            assert app.messages[-1].body == scripted.CHAT_REPLY
        finally:
            app.close()

    def test_an_existing_database_never_seeds(self, server, tmp_path) -> None:
        root = tmp_path / "state"
        app = launch(root, server)  # seed_sample off: the database exists now
        app.play("I enter the hall.")
        app.close()
        set_config(root, seed_sample=True)
        relaunched = launch(root, server)
        try:
            assert len(relaunched.store.stories.list()) == 1  # only the played story
        finally:
            relaunched.close()

    def test_the_knob_off_seeds_nothing(self, app: App) -> None:
        # The scenario default: a fresh database, seed_sample = false.
        assert app.story_id is None
        assert app.store.stories.list() == []


class TestPurge:
    """The home folder deleted — otaku's own folders, and the folder
    itself where they were all it held — with its keys in the OS keychain."""

    def test_a_used_home_folder_is_gone(self, app: App) -> None:
        app.play("I enter the hall.")
        root = app.paths.root
        app.close()
        assert backend_launch.purge(root) == root
        assert not root.exists()

    def test_what_else_the_folder_holds_stays_and_the_folder_with_it(self, app: App) -> None:
        root = app.paths.root
        (root / "notes.txt").write_text("mine", encoding="utf-8")
        app.close()
        backend_launch.purge(root)
        assert sorted(entry.name for entry in root.iterdir()) == ["notes.txt"]

    def test_a_folder_never_made_is_purged_without_a_fault(self, tmp_path: Path) -> None:
        # nothing there, nothing under its keychain service: nothing fails
        backend_launch.purge(tmp_path / "state")


class TestResume:
    def test_a_deleted_remembered_story_starts_fresh(self, app: App) -> None:
        app.play("I enter the hall.")
        app.store.stories.delete(app.story_id)
        relaunched = launch(app.paths.root, app.server)
        try:
            assert relaunched.story_id is None
        finally:
            relaunched.close()

    def test_a_remembered_model_of_a_deleted_provider_reports_and_skips(self, app: App) -> None:
        """The launch's own promise (validation has ONE home there): a
        remembered spec the files no longer make sense of is reported in
        the notices and skipped — the app opens model-less, never a failed
        launch."""
        state_file = app.paths.state_file
        model = app.api.app.get().model
        assert model is not None
        text = state_file.read_text(encoding="utf-8").replace(
            f'"{model.provider}/{model.name}"', '"ghost/model"'
        )
        state_file.write_text(text, encoding="utf-8")
        opened = backend_launch.open_app(app.paths.root)
        try:
            assert Api(opened).app.get().model is None
            assert any(
                "ghost/model" in notice for notice in Api(opened).app.get().launch_facts.notices
            )
        finally:
            opened.close()

    def test_a_role_model_of_a_deleted_provider_reports_and_goes(self, app: App) -> None:
        # The same promise for the model saved for another role: reported,
        # dropped from state.toml — extraction asks the story's model
        # again, dictation has none, nor have decisions.
        app.api.app.update(
            models={
                ModelRole.EXTRACTION: ModelRef("generic", "extract-model"),
                ModelRole.DICTATION: ModelRef("generic", "whisper"),
                ModelRole.DECISION: ModelRef("generic", "judge"),
            }
        )
        state_file = app.paths.state_file
        state_file.write_text(
            state_file.read_text(encoding="utf-8")
            .replace('"generic/extract-model"', '"ghost/extract-model"')
            .replace('"generic/whisper"', '"ghost/whisper"')
            .replace('"generic/judge"', '"ghost/judge"'),
            encoding="utf-8",
        )
        opened = backend_launch.open_app(app.paths.root)
        try:
            facts = Api(opened).app.get()
            assert facts.model is not None
            extraction = facts.models[ModelRole.EXTRACTION]
            assert (extraction.provider, extraction.name) == (
                facts.model.provider,
                facts.model.name,
            )
            assert ModelRole.DICTATION not in facts.models
            assert ModelRole.DECISION not in facts.models
            for gone in ("ghost/extract-model", "ghost/whisper", "ghost/judge"):
                assert any(gone in notice for notice in facts.launch_facts.notices), gone
            saved = tomllib.loads(state_file.read_text(encoding="utf-8"))["models"]
            assert (saved["extraction"], saved["dictation"], saved["decision"]) == ("", "", "")
        finally:
            opened.close()


def set_encryption(root, key: str) -> None:
    set_config(
        root,
        encryption=config_mod.Encryption(provider="command", retrieve_command=f"echo {key}"),
    )


def _wait(condition, timeout: float = 10.0) -> None:
    """Until `condition()` holds — the agents work on a thread of their own."""
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "it never came"
        time.sleep(0.05)


def _v1_database(root) -> Paths:
    """A schema-1 database exactly as version 1 CREATED it, one played
    turn inside: the current DDL with the `messages` block swapped for the
    shipped v1 text (the step's own precondition constant — which
    `test_the_frozen_v1_is_what_the_release_shipped` holds against the
    real tag), run through the same executescript path `database.py`
    uses."""
    paths = Paths.resolve(root)
    paths.ensure_tree()
    v1_ddl = SCHEMA_DDL
    for table, shipped in (
        ("messages", store_v2._V1_MESSAGES),
        ("characters", store_v2._V1_CHARACTERS),
        # Unchanged v1 → v2, so step 3's preconditions ARE the v1 texts.
        ("scenes", store_v3._V2_SCENES),
        ("journals", store_v3._V2_JOURNALS),
        # Unchanged v1 → v3, so step 4's precondition IS the v1 text.
        ("token_usage", store_v4._V3_TOKEN_USAGE),
        # Unchanged v1 → v5, so step 6's precondition IS the v1 text.
        ("stories", store_v6._V5_STORIES),
    ):
        start = v1_ddl.index(f"CREATE TABLE {table}")
        end = v1_ddl.index(");", start) + 1
        v1_ddl = v1_ddl[:start] + shipped + v1_ddl[end:]
    # Version 1 had no `settings` table at all: step 6 creates it — nor
    # the library's `cards` and the index over the cast's link to it, which
    # step 10 creates, nor `states` and its index, which step 16 does, nor
    # `illustrations` and its indexes, which step 17 does.
    for table in ("settings", "cards", "states", "illustrations"):
        start = v1_ddl.index(f"CREATE TABLE {table}")
        v1_ddl = v1_ddl[:start] + v1_ddl[v1_ddl.index(");", start) + 2 :]
    for created in (
        "CREATE UNIQUE INDEX idx_characters_card",
        "CREATE INDEX idx_states_story",
        "CREATE INDEX idx_illustrations_story",
        "CREATE UNIQUE INDEX idx_illustrations_selected_scene",
        "CREATE UNIQUE INDEX idx_illustrations_selected_portrait",
    ):
        index = v1_ddl.index(created)
        v1_ddl = v1_ddl[:index] + v1_ddl[v1_ddl.index(";", index) + 2 :]
    conn = sqlite3.connect(paths.database_file)
    conn.executescript("BEGIN;" + v1_ddl)
    # fmt: off
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?), (?, ?)",
        ("schema_version", "1", "check", check_value(PlainCipher())),
    )
    # fmt: on
    now = datetime.now().astimezone().isoformat()
    # fmt: off
    conn.execute(
        "INSERT INTO stories (id, created_at, updated_at) VALUES (1, ?, ?)", (now, now)
    )
    conn.execute(
        "INSERT INTO messages (id, story_id, role, kind, body, framing, created_at, updated_at)"
        " VALUES (1, 1, 'user', 'dialogue', ?, ?, ?, ?)",
        (b"I enter.", b"TPL", now, now),
    )
    # fmt: on
    conn.execute("UPDATE stories SET head_id = 1 WHERE id = 1")
    # Two replies beside the chain, for step 7's fill: one a provider
    # generated, one a card's greeting (its provider 'card').
    conn.execute(
        "INSERT INTO messages (id, story_id, role, kind, body, provider, created_at, updated_at)"
        " VALUES (2, 1, 'assistant', 'dialogue', ?, 'scenario', ?, ?),"
        " (3, 1, 'assistant', 'dialogue', ?, 'card', ?, ?)",
        (b"The reply.", now, now, b"Greeting.", now, now),
    )
    # A character at the v1 row shape: the added `card` column must land
    # BEHIND these values, or this row's timestamps would shift into it.
    # fmt: off
    conn.execute(
        "INSERT INTO characters (id, story_id, name, description, created_at, updated_at)"
        " VALUES (1, 1, ?, ?, ?, ?)",
        (b"Keeper", b"warden of the gate", now, now),
    )
    # A scene and its journal: rows the v3 step must carry across its
    # table rebuilds, not only re-admit.
    conn.execute(
        "INSERT INTO scenes (id, story_id, start_message_id, end_message_id, summary,"
        " created_at, updated_at) VALUES (1, 1, 1, 1, ?, ?, ?)",
        (b"The entry.", now, now),
    )
    conn.execute(
        "INSERT INTO journals (id, story_id, scene_id, character_id, entry, state,"
        " created_at, updated_at) VALUES (1, 1, 1, 1, ?, ?, ?, ?)",
        (b"I watched.", b"at the gate", now, now),
    )
    # fmt: on
    conn.commit()
    conn.close()
    return paths


def _names_home(monkeypatch, **named: str) -> None:
    """The environment naming the home folder by `named` alone."""
    for name in envvars.HOME:
        monkeypatch.delenv(name, raising=False)
    for name, value in named.items():
        monkeypatch.setenv(name, value)


def _machine(
    monkeypatch, tmp_path, *, is_checkout: bool, own_made: bool, default_made: bool
) -> tuple:
    """A machine whose user folder holds `~/.otaku` where `default_made`,
    with otaku run from a git checkout where `is_checkout` — holding its
    own `data/` where `own_made` — or from an install, the environment
    naming no folder; returns the two folders."""
    _names_home(monkeypatch)
    user = tmp_path / "user"
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    default_folder = user / ".otaku"
    if default_made:
        default_folder.mkdir(parents=True)
    checkout_folder = tmp_path / "checkout"
    own_folder = checkout_folder / "data"
    if own_made:
        own_folder.mkdir(parents=True)
    monkeypatch.setattr(otaku, "checkout_folder", lambda: checkout_folder if is_checkout else None)
    return default_folder, own_folder


def _at_rest(database: Path) -> bytes:
    """The database as it rests on disk: its file, and what its
    write-ahead file holds that a checkpoint has not moved in yet."""
    wal = database.with_name(database.name + "-wal")
    return database.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


def _crash(logs: Path, times: int) -> None:
    """`times` crashes recorded in the error log under `logs`."""
    for _ in range(times):
        try:
            raise RuntimeError("boom")
        except RuntimeError as e:
            otaku_logging.ErrorLog(logs).record("llamacpp [load]", e)


def _request_log(app: App) -> list[dict]:
    """The request log's entries, every day of it, as its files hold them."""
    files = sorted((app.paths.root / "logs").glob("requests-*.jsonl"))
    return [json.loads(line) for path in files for line in path.read_text("utf-8").splitlines()]


def _day(age: int) -> str:
    return (datetime.now().astimezone() - timedelta(days=age)).strftime("%Y%m%d")


def _snapshot_name(age: int) -> str:
    return f"history-{_day(age)}.db"


def _plant_snapshots(backups_dir: Path) -> str:
    """Daily snapshots from 1 to 5 days ago and two migrations' — 10 days
    and a day and a half — each dated by its modification time, beside a
    file of the reader's own; returns that file's name."""
    backups_dir.mkdir(parents=True, exist_ok=True)
    now = time.time()
    aged = {_snapshot_name(age): age for age in range(1, 6)}
    aged |= {"history-schema-v13.db": 10, "history-schema-v14.db": 1.5}
    for name, age in aged.items():
        path = backups_dir / name
        path.write_bytes(b"snapshot")
        os.utime(path, (now - age * 86400, now - age * 86400))
    (backups_dir / "notes.txt").write_text("mine", encoding="utf-8")
    return "notes.txt"


def _plant_logs(logs_dir: Path, *, ages: tuple[int, ...]) -> None:
    """A file of each log for each of `ages` days ago, where none is yet."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    for age in ages:
        for name in (
            f"requests-{_day(age)}.jsonl",
            f"agents-{_day(age)}.log",
            f"system-{_day(age)}.log",
            f"error-{_day(age)}.log",
        ):
            path = logs_dir / name
            if not path.exists():
                path.write_text("planted\n", encoding="utf-8")


def _lines(logs_dir: Path, log: str) -> list[str]:
    """Today's lines of the log named `log`."""
    return (logs_dir / f"{log}-{_day(0)}.log").read_text(encoding="utf-8").splitlines()


def _log_days(logs_dir: Path) -> dict[str, set[str]]:
    """The days each log has a file for."""
    days: dict[str, set[str]] = {}
    for path in logs_dir.iterdir():
        found = re.fullmatch(r"(requests|agents|system|error)-(\d{8})\.(jsonl|log)", path.name)
        if found:
            days.setdefault(found[1], set()).add(found[2])
    return days


def _left_by_old_deletes(database: Path, *, rows: int, share: float = 0.5) -> bytes:
    """Rows written and the first `share` of them deleted the way a build
    without `secure_delete` deleted them, their text left in the free
    pages; returns the marker only the deleted rows carry."""
    marker = f"deleted-{secrets.token_hex(6)}".encode()
    deleted = int(rows * share)
    conn = sqlite3.connect(database)
    try:
        conn.execute("PRAGMA secure_delete = OFF")
        conn.executemany(
            "INSERT INTO history (body, created_at) VALUES (?, ?)",
            (
                ((marker if n < deleted else b"kept") + b"x" * 2000, "2026-11-10")
                for n in range(rows)
            ),
        )
        conn.commit()
        (first,) = conn.execute("SELECT min(id) FROM history").fetchone()
        conn.execute("DELETE FROM history WHERE id < ?", (first + deleted,))
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    return marker


def _free_pages(database: Path) -> int:
    conn = sqlite3.connect(database)
    try:
        return int(conn.execute("PRAGMA freelist_count").fetchone()[0])
    finally:
        conn.close()


def _illustrate(
    store: Store,
    story_id: int,
    *,
    message_id: int | None = None,
    character_id: int | None = None,
    place_name: str | None = None,
    prompt: str = "a picture",
    references: list[str] | None = None,
) -> int:
    """An illustration of the subject named, its picture a file of the
    story's drawings; its id."""
    name = store.files.add_picture(FileType.DRAWING, story_id, CAT + prompt.encode(), "image/jpeg")
    return store.illustrations.add(
        story_id,
        message_id=message_id,
        character_id=character_id,
        place_name=place_name,
        prompt_response={"prompt": prompt},
        drawing_request={"positive_prompt": prompt, "references": references or []},
        picture=Attachment(file=name, width=2, height=2, size=len(CAT)),
        provider="comfyui",
    )


def _selected(store: Store, story_id: int) -> dict[int, bool]:
    """Each of the story's illustrations by id, and whether it is selected."""
    return {each.id: each.selected for each in store.illustrations.list(story_id)}


def _integrations_log(tmp_path) -> list[dict]:
    """Today's integrations log under the scenario's home, each line parsed."""
    logs = _state(tmp_path).logs_dir
    return [
        json.loads(line)
        for path in sorted(logs.glob("integrations-*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def _open(paths: Paths) -> Store:
    return Store.open(paths.database_file, PlainCipher(), backups_dir=paths.backups_dir)


def _sealed(paths: Paths) -> Store:
    """The store over an encrypted database."""
    return Store.open(paths.database_file, Cipher(FILES_KEY), backups_dir=paths.backups_dir)


def _state(tmp_path) -> Paths:
    paths = Paths.resolve(tmp_path / "state")
    paths.ensure_tree()
    return paths


def _files(paths: Paths) -> list:
    folder = paths.database_dir / "files"
    return sorted(folder.iterdir()) if folder.is_dir() else []


def _attach(store: Store, story_id: int, data: bytes) -> Attachment:
    """A picture into the folder under the story's number, and the row
    that names it."""
    name = store.files.add_picture(FileType.STORY, story_id, data, "image/jpeg")
    return Attachment(file=name, width=2, height=2, size=len(data))


def _unsealed(paths: Paths, value: str) -> str:
    return encryption.unseal(value, key_file=paths.config_key_file, service=paths.keychain_service)


def _meta_version(paths: Paths) -> str:
    conn = sqlite3.connect(paths.database_file)
    value = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0]
    conn.close()
    return str(value)


def _master(paths: Paths) -> list[tuple]:
    conn = sqlite3.connect(paths.database_file)
    rows = conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    conn.close()
    return rows


def _insert_kind(conn, kind: str) -> None:
    _insert_row(conn, "user", kind)


def _insert_row(conn, role: str, kind: str) -> None:
    now = datetime.now().astimezone().isoformat()
    # fmt: off
    conn.execute(
        "INSERT INTO messages (story_id, role, kind, body, created_at, updated_at)"
        " VALUES (1, ?, ?, ?, ?, ?)",
        (role, kind, b"x", now, now),
    )
    # fmt: on
    conn.commit()


def _say(store: Store, story_id: int, body: str) -> int:
    """A turn played on from the story's head; its id."""
    head = store.stories.get_head(story_id)
    return store.stories.append(story_id, Message(role="user", body=body), after=head)


def _ticking(monkeypatch) -> None:
    """The store's clock a second on at every write, as turns played by
    hand are — step 12 tells a copy from a turn of its own by the second."""
    clock = itertools.count()
    start = datetime(2026, 1, 1).astimezone()

    def now() -> str:
        return (start + timedelta(seconds=next(clock))).isoformat(timespec="seconds")

    monkeypatch.setattr(Database, "now", staticmethod(now))


def _taken_back(paths: Paths, version: int) -> None:
    """A database this build wrote, put back to what `version` shipped:
    each later step's tables as the step found them — the record format is
    positional, so the rows read as that version's — the fork points step
    12 works out and the columns steps 14 and 15 add emptied, the tables
    steps 16 and 17 create dropped, and the stamp set: what the ladder
    takes up."""
    undo = {
        # the table it created is dropped below; the kinds it widened narrowed
        17: (("messages", store_v17._V16_MESSAGES),),
        16: (),  # rewrote none: the table it created is dropped below
        15: (("cards", store_v15._V14_CARDS),),
        14: (("messages", store_v14._V13_MESSAGES),),
        13: (("cards", store_v13._V12_CARDS), ("characters", store_v13._V12_CHARACTERS)),
        12: (("stories", store_v12._V11_STORIES),),
        11: (("cards", store_v11._V10_CARDS),),
    }
    conn = sqlite3.connect(paths.database_file)
    if version < 12:
        conn.execute("UPDATE stories SET forked_from_message_id = NULL")
    if version < 14:
        conn.execute("UPDATE messages SET pinned = 0, word_count = NULL")
    if version < 15:
        conn.execute("UPDATE cards SET original_file = NULL")
    if version < 16:
        conn.execute("DROP TABLE states")  # its index goes with it
    if version < 17:
        conn.execute("DROP TABLE illustrations")  # its indexes go with it
    conn.execute("PRAGMA writable_schema = ON")
    for step in range(int(SCHEMA_VERSION), version, -1):
        for table, ddl in undo[step]:
            conn.execute(
                "UPDATE sqlite_master SET sql = ? WHERE type = 'table' AND name = ?", (ddl, table)
            )
    (cookie,) = conn.execute("PRAGMA schema_version").fetchone()
    conn.execute(f"PRAGMA schema_version = {cookie + 1}")
    conn.execute("PRAGMA writable_schema = OFF")
    conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (str(version),))
    conn.commit()
    conn.close()


def _raise(conn) -> None:
    raise RuntimeError("boom")
