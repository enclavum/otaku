"""Ollama smokes — the plumbing only a live server proves.

Marked `live` (deselect with `-m "not live"`); they skip themselves when
ollama isn't listening or the model isn't pulled. The server is assumed
to be running with its model available; the spec comes from
OTAKU_TEST_MODEL, default ollama/gemma3. A small model's output is not
deterministic, so these assert that otaku behaves — streams, persists,
survives an extraction attempt — not that the model answers well.
The dictation smoke writes down a sentence spoken by this machine's
voice with OTAKU_LIVE_OLLAMA_DICTATION_MODEL, default the first model it
files for dictation (one that takes audio: gemma4:e4b); it skips where
no dictation model is offered. The decision smoke puts a question of
each type to OTAKU_LIVE_OLLAMA_DECISION_MODEL, default the first model
it files as a decision model; it skips where none is offered.
"""

import os
from pathlib import Path

import httpx
import pytest

from otaku.providers.clients.ollama import OllamaClient
from otaku.settings.providers import ProviderConfig
from scenarios.support.live import (
    assert_decided,
    assert_written_down,
    decision_model,
    dictation_model,
    spoken_wav,
)
from scenarios.support.live import live_app as build_app

SPEC = os.environ.get("OTAKU_TEST_MODEL", "ollama/gemma3")
URL = "http://127.0.0.1:11434/v1"
DICTATION_MODEL = os.environ.get("OTAKU_LIVE_OLLAMA_DICTATION_MODEL", "")
DECISION_MODEL = os.environ.get("OTAKU_LIVE_OLLAMA_DECISION_MODEL", "")

pytestmark = pytest.mark.live


class TestOllama:
    def test_a_turn_streams_and_persists(self, live_app) -> None:  # type: ignore[no-untyped-def]
        live_app.play("Ответь одним словом: да или нет?")
        chain = live_app.store.stories.get_messages(live_app.story_id)
        assert chain[0].role == "user"
        assert chain[1].role == "assistant"
        assert chain[1].body.strip()

    def test_an_extraction_attempt_never_crashes(self, live_app, capsys) -> None:  # type: ignore[no-untyped-def]
        live_app.play("Меня зовут Кассиан. Я вхожу в тёмную часовню на болоте.")
        live_app.play("Я зажигаю факел и осматриваюсь.")
        live_app.play("/extract")
        out = capsys.readouterr().out
        story_id = live_app.story_id
        ids = live_app.store.stories.get_messages_ids(story_id)
        if "closed" in out:  # the model produced parseable JSON
            assert live_app.store.scenes.get_current(story_id, ids)
        else:  # it did not — the tail stays open, the app stays up
            assert "failed" in out or "Nothing new" in out

    def test_a_recording_is_written_down(self, live_app, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
        model = dictation_model(live_app, "ollama", DICTATION_MODEL)
        assert_written_down(live_app, "ollama", model, spoken_wav(tmp_path))

    def test_typed_questions_are_decided(self, client: OllamaClient) -> None:
        assert_decided(client, decision_model(client, DECISION_MODEL))


@pytest.fixture
def client() -> OllamaClient:
    return OllamaClient(ProviderConfig(name="ollama", url=URL))


@pytest.fixture
def live_app(tmp_path: Path, server):  # type: ignore[no-untyped-def]
    provider_name, _, model = SPEC.partition("/")
    try:
        models = httpx.get(f"{URL}/models", timeout=3.0).json()["data"]
    except Exception:
        pytest.skip(f"no server at {URL}")
    if not any(model in m["id"] for m in models):
        pytest.skip(f"{model!r} is not pulled (ollama pull {model})")
    app = build_app(tmp_path, server, ProviderConfig(name=provider_name, url=URL), model)
    yield app
    app.close()
