"""The app itself: the model each role asks — the one it plays with,
/model, switched and remembered, written down as its provider lists it;
the one lore extraction asks, its own or the model in use; the one that
writes down what is said, none until one is saved; the one decisions
ask, none until one is saved either — and the update check, once a day,
named on the next launch's banner.
"""

import datetime
import http.server
import re
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

import otaku
from otaku import __version__
from otaku import update as updater
from otaku.backend.api import ModelRef, ModelRole, Refused
from otaku.backend.app.core.schemas import AppInfo, ModelInUse
from otaku.backend.app.paths import Paths
from otaku.settings import state as state_file
from otaku.terminal.screens import models as screen_models
from scenarios.support import server as scripted
from scenarios.support.harness import App, launch, set_config, set_config_provider
from scenarios.support.server import ModelServer

# Key escape sequences, for pipe input.
_DOWN = "\x1b[B"
# A recording as the engine is sent one: the scripted server reads no audio.
_RECORDING = b"RIFF\x00\x00\x00\x00WAVEfmt "


class TestModel:
    def test_a_direct_switch_keeps_the_context_and_changes_the_wire(self, app: App, capsys) -> None:
        app.play("I enter the hall.")
        app.play("/model generic/other-model")
        app.play("I look around.")
        assert app.server.requests[-1]["model"] == "other-model"
        # The story context traveled with the switch.
        assert [m.body for m in app.messages][:2] == [
            "I enter the hall.",
            scripted.CHAT_REPLY,
        ]

    def test_the_switch_is_remembered_as_last_used(self, app: App) -> None:
        app.play("/model generic/other-model")
        relaunched = launch(app.paths.root, app.server)
        assert _model(relaunched) == "other-model"
        relaunched.close()

    def test_a_model_name_with_a_quote_survives_the_state_file(self, app: App) -> None:
        app.play('/model generic/oddly"named')
        relaunched = launch(app.paths.root, app.server)
        assert _model(relaunched) == 'oddly"named'
        relaunched.close()

    def test_a_saved_parameter_the_model_rejects_is_said_at_the_switch(
        self, app: App, capsys
    ) -> None:
        # A hand-edited models.toml is the only way in. The launch says
        # such a thing before the banner; a switch has to say it where it
        # happens, or the session drops a parameter in silence.
        app.paths.models_file.write_text("[other-model]\nbogus = 1\n", encoding="utf-8")
        capsys.readouterr()
        app.play("/model generic/other-model")
        assert "bogus" in capsys.readouterr().out
        assert "bogus" not in _params(app)

    def test_cancelling_the_picker_keeps_the_model(self, app: App, monkeypatch) -> None:
        monkeypatch.setattr(screen_models, "pick", lambda *args, **kwargs: None)
        app.play("/model")
        assert _model(app) == "test-model"

    def test_a_model_chosen_is_written_down_as_its_provider_lists_it(self, tmp_path) -> None:
        # Ollama lists a bare name under its ":latest" tag: a model chosen
        # without the tag is remembered as listed, so its own settings are
        # saved under the name the engine serves — and the spelling given
        # stands where nothing lists the model.
        server = scripted.ModelServer(models=("test-model:latest",), managed=True)
        try:
            set_config_provider(tmp_path / "state", server, name="ollama")
            app = launch(tmp_path / "state", server, spec="ollama/test-model")
            try:
                assert _spec(app) == _listed(app) == "ollama/test-model:latest"
                app.play("/model ollama/absent")
                assert _spec(app) == _listed(app) == "ollama/absent"
            finally:
                app.close()
        finally:
            server.close()

    def test_a_model_remembered_otherwise_is_rowed_as_listed(self, tmp_path) -> None:
        # A state.toml written before the rule names the bare spelling: the
        # model in use stays as remembered, and both pickers still find it
        # where its provider rows it (`listed_name`).
        server = scripted.ModelServer(models=("test-model:latest",), managed=True)
        try:
            root = tmp_path / "state"
            set_config_provider(root, server, name="ollama")
            Paths.resolve(root).state_file.write_text(
                'model = "ollama/test-model"\n', encoding="utf-8"
            )
            app = launch(root, server, spec=None)
            try:
                assert _spec(app) == "ollama/test-model"
                assert _listed(app) == "ollama/test-model:latest"
            finally:
                app.close()
        finally:
            server.close()

    def test_the_model_in_use_is_never_unpinned(self, app: App) -> None:
        # A story always has a model: the way off one is another.
        with pytest.raises(Refused):
            _set(app, ModelRole.WRITING, None)
        assert _spec(app) == "generic/test-model"

    def test_a_model_ollama_serves_from_the_cloud_is_on_the_cloud(self, tmp_path) -> None:
        # The session reads where the MODEL runs: the prompt's cloud
        # marker says so, and the banner's context ask is not sent
        # across the internet — while a model the same Ollama runs here
        # stays local.
        server = scripted.ModelServer(models=("local-model", "cloud"), managed=True)
        server.remote = {"cloud"}
        server.loaded = {"local-model"}
        try:
            set_config_provider(tmp_path / "state", server, name="ollama")
            app = launch(tmp_path / "state", server, spec="ollama/cloud")
            try:
                assert _info(app).on_cloud
                assert _window(app) is None
                app.play("/model ollama/local-model")
                assert not _info(app).on_cloud
                assert _window(app) == 8192
            finally:
                app.close()
        finally:
            server.close()


class TestAStorysCloud:
    """Whether what is typed in a story leaves the machine: the app's
    roles, or the story's supervisor asking a model of its own on a
    hosted catalog while it is on."""

    def test_a_supervisor_asking_a_hosted_model_puts_the_story_on_the_cloud(self, tmp_path) -> None:
        server = scripted.ModelServer(models=("local-model", "cloud"), managed=True)
        server.remote = {"cloud"}
        server.loaded = {"local-model"}
        try:
            set_config_provider(tmp_path / "state", server, name="ollama")
            app = launch(tmp_path / "state", server, spec="ollama/local-model")
            try:
                story = app.ensure_story()
                assert not app.api.stories.get(story).is_on_cloud
                settings = app.api.stories.settings
                settings.update(story, "supervisor", values={"model": "ollama/cloud"})
                assert app.api.stories.get(story).is_on_cloud
                assert not _info(app).on_cloud  # the app holds no story
                settings.update(story, "supervisor", enabled=False)
                assert not app.api.stories.get(story).is_on_cloud
                settings.update(story, "supervisor", enabled=True, values={"model": ""})
                assert not app.api.stories.get(story).is_on_cloud
            finally:
                app.close()
        finally:
            server.close()

    def test_a_story_is_on_the_cloud_wherever_the_app_is(self, tmp_path) -> None:
        server = scripted.ModelServer(models=("local-model", "cloud"), managed=True)
        server.remote = {"cloud"}
        try:
            set_config_provider(tmp_path / "state", server, name="ollama")
            app = launch(tmp_path / "state", server, spec="ollama/cloud")
            try:
                assert app.api.stories.get(app.ensure_story()).is_on_cloud
            finally:
                app.close()
        finally:
            server.close()


class TestExtractionModel:
    """Lore extraction asks the story's model unless another is saved for
    it: saved from either picker, remembered, kept across a switch of
    the story's model, and unset back to it."""

    def test_a_saved_model_is_remembered_and_kept_across_a_switch(self, app: App) -> None:
        _set(app, ModelRole.EXTRACTION, ModelRef("generic", "extract-model"))
        app.play("/model generic/other-model")
        assert _asks(app, ModelRole.EXTRACTION) == "generic/extract-model"
        relaunched = launch(app.paths.root, app.server)
        try:
            assert _saved(relaunched, ModelRole.EXTRACTION) == "generic/extract-model"
            assert _model(relaunched) == "other-model"
        finally:
            relaunched.close()

    def test_unset_returns_extraction_to_the_story_model(self, app: App) -> None:
        _set(app, ModelRole.EXTRACTION, ModelRef("generic", "extract-model"))
        _set(app, ModelRole.EXTRACTION, None)
        assert _saved(app, ModelRole.EXTRACTION) == ""
        assert _asks(app, ModelRole.EXTRACTION) == "generic/test-model"
        app.play("/model generic/other-model")
        assert _asks(app, ModelRole.EXTRACTION) == "generic/other-model"

    def test_the_saved_model_again_or_an_unset_of_none_changes_nothing(self, app: App) -> None:
        # Idempotent: what already stands answers success and writes
        # nothing; a provider that is not configured is refused.
        _set(app, ModelRole.EXTRACTION, None)
        assert _saved(app, ModelRole.EXTRACTION) == ""
        _set(app, ModelRole.EXTRACTION, ModelRef("generic", "extract-model"))
        _set(app, ModelRole.EXTRACTION, ModelRef("generic", "extract-model"))
        with pytest.raises(Refused):
            _set(app, ModelRole.EXTRACTION, ModelRef("nowhere", "extract-model"))
        assert _asks(app, ModelRole.EXTRACTION) == "generic/extract-model"

    def test_the_story_model_is_never_saved_for_extraction_apart(self, app: App) -> None:
        # Extraction asks the story's model anyway, so naming it saves
        # nothing of its own — and switching the story onto the model
        # saved for extraction folds that one in: both follow the next
        # switch.
        _set(app, ModelRole.EXTRACTION, ModelRef("generic", "test-model"))
        assert _saved(app, ModelRole.EXTRACTION) == ""
        _set(app, ModelRole.EXTRACTION, ModelRef("generic", "extract-model"))
        app.play("/model generic/extract-model")
        assert _saved(app, ModelRole.EXTRACTION) == ""
        app.play("/model generic/other-model")
        assert _asks(app, ModelRole.EXTRACTION) == "generic/other-model"

    def test_the_pass_asks_the_saved_model_and_the_turns_the_story_model(self, app: App) -> None:
        _set(app, ModelRole.EXTRACTION, ModelRef("generic", "extract-model"))
        for i in range(3):
            app.play(f"Turn number {i}.")
        app.play("/extract")
        chats = [r for r in app.server.requests if "messages" in r]
        analyst = [
            r
            for r in chats
            if "You are a story analyst" in scripted.content_text(r["messages"][-1])
        ]
        assert {r["model"] for r in analyst} == {"extract-model"}
        assert {r["model"] for r in chats if r not in analyst} == {"test-model"}
        story_id = app.story_id
        made = {(s.provider, s.model) for s in app.store.scenes.list(story_id)}
        assert made == {("generic", "extract-model")}

    def test_a_hosted_extraction_model_lights_the_cloud_marker(
        self, server: ModelServer, tmp_path
    ) -> None:
        # What is typed leaves the machine on the next idle pass: the
        # marker says so while idle extraction runs, and nothing is known
        # to leave while it is off.
        for enabled in (True, False):
            root = tmp_path / str(enabled) / "state"
            set_config(root, lore_enabled=enabled)
            set_config_provider(root, server, name="llamacpp")
            set_config_provider(root, server, name="openrouter")
            app = launch(root, server, spec="llamacpp/test-model")
            try:
                assert not _info(app).on_cloud
                _set(app, ModelRole.EXTRACTION, ModelRef("openrouter", "cloud-model"))
                assert _info(app).on_cloud is enabled
            finally:
                app.close()


class TestDictationModel:
    """Dictation has no model until one is saved for it — one of its
    kind, here oMLX's speech-to-text — remembered and unset back to none;
    what is said goes up to it and comes back written down."""

    @pytest.fixture
    def omlx(self, tmp_path) -> Iterator[App]:
        """The app over an oMLX serving a chat model, played with, and a
        speech-to-text one."""
        server = scripted.ModelServer(models=("test-model", "stt"))
        server.status = True
        server.types = {"test-model": "llm", "stt": "audio_stt"}
        set_config_provider(tmp_path / "state", server, name="omlx")
        app = launch(tmp_path / "state", server, spec="omlx/test-model")
        try:
            yield app
        finally:
            app.close()
            server.close()

    def test_none_is_saved_until_one_is_chosen(self, omlx: App) -> None:
        assert ModelRole.DICTATION not in _info(omlx).models
        with pytest.raises(Refused):
            omlx.api.app.dictation.create(validate_only=True)
        with pytest.raises(Refused):
            omlx.api.app.dictation.create(audio=_RECORDING, audio_format="wav")
        assert omlx.server.uploads == []

    def test_what_is_said_goes_to_the_saved_model_and_comes_back_written_down(
        self, omlx: App
    ) -> None:
        _set(omlx, ModelRole.DICTATION, ModelRef("omlx", "stt"))
        check = omlx.api.app.dictation.create(validate_only=True)
        assert (check.model.provider, check.model.name) == ("omlx", "stt")
        assert check.audio_formats[0] == "wav"
        written = omlx.api.app.dictation.create(audio=_RECORDING, audio_format="wav")
        assert written.value.text == omlx.server.transcript
        (upload,) = omlx.server.uploads
        assert upload["fields"]["model"] == "stt"
        assert upload["file"]["data"] == _RECORDING

    def test_what_the_engine_answers_without_text_is_refused(self, omlx: App) -> None:
        _set(omlx, ModelRole.DICTATION, ModelRef("omlx", "stt"))
        omlx.server.transcript = None
        with pytest.raises(Refused):
            omlx.api.app.dictation.create(audio=_RECORDING, audio_format="wav")

    def test_a_saved_model_is_remembered_and_unset_back_to_none(self, omlx: App) -> None:
        _set(omlx, ModelRole.DICTATION, ModelRef("omlx", "stt"))
        relaunched = launch(omlx.paths.root, omlx.server, spec="omlx/test-model")
        try:
            assert _asks(relaunched, ModelRole.DICTATION) == "omlx/stt"
            _set(relaunched, ModelRole.DICTATION, None)
            assert ModelRole.DICTATION not in _info(relaunched).models
            assert _saved(relaunched, ModelRole.DICTATION) == ""
        finally:
            relaunched.close()

    def test_a_model_of_the_other_kind_is_refused_for_either_role(self, omlx: App) -> None:
        with pytest.raises(Refused):
            _set(omlx, ModelRole.DICTATION, ModelRef("omlx", "test-model"))
        with pytest.raises(Refused):
            _set(omlx, ModelRole.WRITING, ModelRef("omlx", "stt"))
        assert ModelRole.DICTATION not in _info(omlx).models
        assert _spec(omlx) == "omlx/test-model"

    def test_a_hosted_dictation_model_lights_the_cloud_marker(
        self, server: ModelServer, tmp_path
    ) -> None:
        # What is said leaves the machine at the next recording, whether
        # or not idle extraction runs.
        root = tmp_path / "state"
        set_config(root, lore_enabled=False)
        set_config_provider(root, server, name="llamacpp")
        set_config_provider(root, server, name="openrouter")
        app = launch(root, server, spec="llamacpp/test-model")
        try:
            assert not _info(app).on_cloud
            _set(app, ModelRole.DICTATION, ModelRef("openrouter", "cloud-whisper"))
            assert _info(app).on_cloud
        finally:
            app.close()


class TestDecisionModel:
    """Decisions have no model until one is saved for them — one of its
    kind, here oMLX's decision model — remembered and unset back to none."""

    @pytest.fixture
    def omlx(self, tmp_path) -> Iterator[App]:
        """The app over an oMLX serving a chat model, played with, and a
        decision one."""
        server = scripted.ModelServer(models=("test-model", "judge"))
        server.status = True
        server.types = {"test-model": "llm", "judge": "decision"}
        set_config_provider(tmp_path / "state", server, name="omlx")
        app = launch(tmp_path / "state", server, spec="omlx/test-model")
        try:
            yield app
        finally:
            app.close()
            server.close()

    def test_none_is_saved_until_one_is_chosen(self, omlx: App) -> None:
        assert ModelRole.DECISION not in _info(omlx).models
        assert _saved(omlx, ModelRole.DECISION) == ""

    def test_a_saved_model_is_remembered_and_unset_back_to_none(self, omlx: App) -> None:
        _set(omlx, ModelRole.DECISION, ModelRef("omlx", "judge"))
        relaunched = launch(omlx.paths.root, omlx.server, spec="omlx/test-model")
        try:
            assert _asks(relaunched, ModelRole.DECISION) == "omlx/judge"
            assert _spec(relaunched) == "omlx/test-model"  # the story's model never moved
            _set(relaunched, ModelRole.DECISION, None)
            assert ModelRole.DECISION not in _info(relaunched).models
            assert _saved(relaunched, ModelRole.DECISION) == ""
        finally:
            relaunched.close()

    def test_a_model_of_another_kind_is_refused_and_a_decision_model_for_any_other_role(
        self, omlx: App
    ) -> None:
        with pytest.raises(Refused):
            _set(omlx, ModelRole.DECISION, ModelRef("omlx", "test-model"))
        for role in (ModelRole.WRITING, ModelRole.EXTRACTION, ModelRole.DICTATION):
            with pytest.raises(Refused):
                _set(omlx, role, ModelRef("omlx", "judge"))
        assert ModelRole.DECISION not in _info(omlx).models
        assert _spec(omlx) == _asks(omlx, ModelRole.EXTRACTION) == "omlx/test-model"

    def test_a_hosted_decision_model_lights_the_cloud_marker(
        self, server: ModelServer, tmp_path
    ) -> None:
        # What is typed leaves the machine with the questions asked about
        # it, whether or not idle extraction runs.
        root = tmp_path / "state"
        set_config(root, lore_enabled=False)
        set_config_provider(root, server, name="llamacpp")
        set_config_provider(root, server, name="openrouter")
        app = launch(root, server, spec="llamacpp/test-model")
        try:
            assert not _info(app).on_cloud
            _set(app, ModelRole.DECISION, ModelRef("openrouter", "cloud-judge"))
            assert _info(app).on_cloud
            _set(app, ModelRole.DECISION, None)
            assert not _info(app).on_cloud
        finally:
            app.close()


class TestUpdateCheck:
    """Once more than 24 hours have passed since the last ask, the moment
    taken before asking; the answer named on the NEXT launch's banner,
    where it is later than this otaku."""

    def test_the_answer_is_named_on_the_next_launch_only(self, app: App) -> None:
        asked = _Asker("99.0.0")
        app.backend.check_for_update(asked)
        _waited(lambda: _state(app).update_latest_version == "99.0.0")
        assert app.api.app.get().launch_facts.newer_version == ""  # this launch's banner is out
        relaunched = launch(app.paths.root, app.server)
        assert relaunched.api.app.get().launch_facts.newer_version == "99.0.0"
        relaunched.close()

    def test_it_asks_again_only_after_24_hours(self, app: App) -> None:
        now = datetime.datetime.now(datetime.UTC)
        for hours_ago, times in ((23, 0), (25, 1)):
            last = (now - datetime.timedelta(hours=hours_ago)).isoformat(timespec="seconds")
            state_file.save(app.paths.state_file, replace(_state(app), update_checked_at=last))
            asked = _Asker(None)
            app.backend.check_for_update(asked)
            time.sleep(0.2)
            assert asked.times == times, hours_ago

    def test_it_asks_once_within_the_24_hours(self, app: App) -> None:
        asked = _Asker("99.0.0")
        app.backend.check_for_update(asked)
        _waited(lambda: _state(app).update_latest_version == "99.0.0")
        app.backend.check_for_update(asked)
        time.sleep(0.2)
        assert asked.times == 1

    def test_an_ask_that_fails_is_not_repeated_within_24_hours(self, app: App) -> None:
        asked = _Asker(None)
        app.backend.check_for_update(asked)
        _waited(lambda: asked.times == 1)
        app.backend.check_for_update(asked)
        time.sleep(0.2)
        assert asked.times == 1
        assert _state(app).update_checked_at and _state(app).update_latest_version == ""

    def test_turned_off_it_never_asks(self, app: App) -> None:
        set_config(app.paths.root, check_updates=False)
        asked = _Asker("99.0.0")
        app.backend.check_for_update(asked)
        time.sleep(0.2)
        assert asked.times == 0
        assert _state(app).update_checked_at == ""

    def test_turned_off_by_the_environment_it_never_asks(self, app: App, monkeypatch) -> None:
        monkeypatch.setenv("OTAKU_DISABLE_UPDATE_CHECK", "1")  # over config.toml's true
        asked = _Asker("99.0.0")
        app.backend.check_for_update(asked)
        time.sleep(0.2)
        assert asked.times == 0
        assert _state(app).update_checked_at == ""

    def test_the_variable_set_blank_leaves_it_on(self, app: App, monkeypatch) -> None:
        monkeypatch.setenv("OTAKU_DISABLE_UPDATE_CHECK", " ")
        asked = _Asker(None)
        app.backend.check_for_update(asked)
        _waited(lambda: asked.times == 1)

    def test_a_config_from_before_the_check_gets_its_switch_at_the_launch(self, app: App) -> None:
        config = app.paths.config_file
        config.write_text(
            "".join(
                row
                for row in config.read_text(encoding="utf-8").splitlines(True)
                if "check_updates" not in row
            ),
            encoding="utf-8",
        )
        relaunched = launch(app.paths.root, app.server)
        assert "check_updates = true" in config.read_text(encoding="utf-8")
        relaunched.close()

    def test_this_version_announced_names_nothing(self, app: App) -> None:
        state_file.save(
            app.paths.state_file, replace(_state(app), update_latest_version=__version__)
        )
        relaunched = launch(app.paths.root, app.server)
        assert relaunched.api.app.get().launch_facts.newer_version == ""
        relaunched.close()

    def test_otakus_own_init_reads_as_its_version(self) -> None:
        # The promise to every installed copy: the file keeps its place and
        # its `__version__` line its shape, or old clients stop seeing updates.
        init = (Path(otaku.__file__).parent / "__init__.py").read_text(encoding="utf-8")
        found = re.search(r'__version__\s*=\s*\\?"(\d+\.\d+\.\d+)\\?"', init)
        assert found and found.group(1) == __version__

    def test_the_file_reads_as_its_version_through_a_redirect(self, monkeypatch) -> None:
        with _Serving("1.2.3\n", redirected=True) as url:
            monkeypatch.setenv("OTAKU_UPDATE_URL", url)
            assert updater.fetch_latest_version() == "1.2.3"

    def test_no_answer_where_the_file_is_not_in_shape_or_out_of_reach(self, monkeypatch) -> None:
        for body in (
            "0.9.0rc1\n",
            "v0.9.0\n",
            '__version__ = "0.9.0"\n',
            "<html>Not Found</html>",
            "",
        ):
            with _Serving(body) as url:
                monkeypatch.setenv("OTAKU_UPDATE_URL", url)
                assert updater.fetch_latest_version() is None, body
        with _Serving("0.9.0\n", status=404) as url:
            monkeypatch.setenv("OTAKU_UPDATE_URL", url)
            assert updater.fetch_latest_version() is None
        monkeypatch.setenv("OTAKU_UPDATE_URL", "http://127.0.0.1:9/")
        assert updater.fetch_latest_version() is None


def _info(app: App) -> AppInfo:
    return app.api.app.get()


def _in_use(app: App) -> ModelInUse:
    model = _info(app).model
    assert model is not None, "no model in use"
    return model


def _spec(app: App) -> str:
    """The model in use as state.toml names it, "provider/name"."""
    return f"{_in_use(app).provider}/{_in_use(app).name}"


def _listed(app: App) -> str:
    """The model in use as its provider lists it — where a picker rows it."""
    return f"{_in_use(app).provider}/{_in_use(app).listed_name}"


def _set(app: App, role: ModelRole, model: ModelRef | None) -> None:
    """`model` saved for `role`, None unsetting it — as either picker
    saves it."""
    app.api.app.update(models={role: model})


def _asks(app: App, role: ModelRole) -> str:
    """The model `role` asks, "provider/name"; "" for none."""
    model = _info(app).models.get(role)
    return f"{model.provider}/{model.name}" if model is not None else ""


def _saved(app: App, role: ModelRole) -> str:
    """The model state.toml saves for `role`, "provider/name"; "" for
    none."""
    return _state(app).models.get(role, "")


def _window(app: App) -> int | None:
    """The context window of the model in use; None while not known."""
    model = _info(app).model
    return model.context_window if model is not None else None


def _model(app: App) -> str:
    """The bare name of the model in use; "" for none."""
    model = _info(app).model
    return model.name if model is not None else ""


def _params(app: App) -> dict[str, object]:
    """The parameters saved for the model in use, each its kind's own
    value."""
    return {p.name: p.value for p in app.model_settings().parameters if p.value is not None}


class _Asker:
    """A stand-in for the cli's ask: answers `version`, counting the asks."""

    def __init__(self, version: str | None) -> None:
        self.version = version
        self.times = 0

    def __call__(self) -> str | None:
        self.times += 1
        return self.version


class _Serving:
    """A file served on a free local port for the block — the announced
    version's stand-in for GitHub; `redirected`, behind a redirect to where
    it is kept, as GitHub serves a release's files."""

    def __init__(self, body: str, *, status: int = 200, redirected: bool = False) -> None:
        encoded = body.encode()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if redirected and self.path != "/kept":
                    self.send_response(302)
                    self.send_header("Location", "/kept")
                    self.end_headers()
                    return
                self.send_response(status)
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, *_: object) -> None:
                pass

        self._server = http.server.HTTPServer(("127.0.0.1", 0), Handler)

    def __enter__(self) -> str:
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self._server.server_address[1]}/otaku/__init__.py"

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()


def _state(app: App) -> state_file.StateConfig:
    return state_file.load(app.paths.state_file)[0]


def _waited(holds, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not holds():
        assert time.monotonic() < deadline, "never came"
        time.sleep(0.02)
