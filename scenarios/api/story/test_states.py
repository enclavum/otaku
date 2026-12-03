"""A story's states: what the supervisor made of the story at each
message, as the store keeps them — the update the model reported and the
record of the state there, one state to a message, a second taking its
place, the newest on the story's chain, an undone message's left out
until the story stands there again, a fork's copies, a deleted story's
gone with it, and the texts sealed with the story — written through
the store, as the supervisor writes them; and the author's edits laid on
a record, which a second state at the message keeps and a fork copies.

The terminal shows them two ways. The state box (Ctrl+K) holds the
newest state, every value edited where it stands — Enter opens it,
Enter saves, Esc gives up, `r` takes an edit back — each written as a
merge patch on the state's edits. The dossier's States tab is there only
while `[terminal] show_states_tab` is on; `g` on a reply runs a review
there, reading the story as its dialog's method says, and, ticked to go
on, one at every reply after it in turn; Esc gives a run up — its
columns laid out by the supervisor's schema, which the interface answers
as its outline: the schema's keys in its order, by name.
"""

import contextlib
import json
from importlib.resources import files
from pathlib import Path

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from otaku.backend.app.paths import Paths
from otaku.encryption import Cipher, PlainCipher
from otaku.store import Store
from otaku.store.schema import Message, State
from otaku.terminal.screens import dossier as screen_dossier
from otaku.terminal.screens import state as screen_state
from otaku.terminal.screens.dossier import states as states_tab
from scenarios.api.story.test_agents import (
    by,
    supervised,
    supervisor_calls,
    supervisor_script,
    wait_for_state,
    wait_until,
)
from scenarios.support import server as scripted
from scenarios.support.harness import App, launch, set_config
from scenarios.support.screens import (
    DOWN,
    ENTER,
    ESC,
    RIGHT,
    SHIFT_DOWN,
    SHIFT_UP,
    SPACE,
    UP,
    run_screen,
)

UPDATE = {"stage": {"left": ["Ilse"]}, "setting": {"place": "down the stair"}}
# A record the state box is opened on.
BOXED = {
    "setting": {"place": "The crypt", "date": "1888-03-12", "time": "night", "days_passed": 2},
    "characters": {"Ilse": {"Health": "Bruised"}},
}
# Ctrl+U in the state box's editor: what was typed, wiped.
WIPE = "\x15"
RECORD = {"setting": {"place": "the crypt vault"}, "characters": {"Мара": {}}}
EDITS = {"setting": {"place": "the ossuary"}}


class TestStates:
    def test_a_state_keeps_the_update_and_the_record_as_given(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        made = app.store.states.set(
            story, reply, update=UPDATE, record=RECORD, provider="generic", model="test-model"
        )
        state = _state(app, reply)
        assert (state.id, state.message_id) == (made, reply)
        assert (state.update, state.record) == (UPDATE, RECORD)
        assert (state.provider, state.model) == ("generic", "test-model")

    def test_a_state_no_model_reported_has_no_update(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        app.store.states.set(story, reply, record=RECORD)
        state = _state(app, reply)
        assert (state.update, state.record) == (None, RECORD)
        assert (state.provider, state.model) == (None, None)

    def test_a_message_without_a_state_has_none(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        assert app.store.states.get(reply) is None
        assert app.store.states.get_latest(story, app.store.stories.get_messages_ids(story)) is None

    def test_a_message_has_one_state_and_a_second_takes_its_place(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        first = app.store.states.set(
            story, reply, update=UPDATE, record=RECORD, provider="generic", model="one"
        )
        again = app.store.states.set(
            story, reply, record={"setting": {"place": "the stair"}}, model="another"
        )
        state = _state(app, reply)
        assert again == first == state.id
        assert (state.update, state.record, state.model) == (
            None,
            {"setting": {"place": "the stair"}},
            "another",
        )


class TestOverrides:
    """The author's edits of a state: none until made, replaced whole by
    each write, an empty one none; a review at the message again keeps
    them."""

    def test_a_state_has_none_until_the_author_makes_some(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        app.store.states.set(story, reply, update=UPDATE, record=RECORD)
        assert _state(app, reply).overrides == {}

    def test_a_write_replaces_them_and_an_empty_one_takes_them_all_back(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        app.store.states.set(story, reply, update=UPDATE, record=RECORD)
        assert app.store.states.set_overrides(reply, EDITS)
        state = _state(app, reply)
        assert (state.record, state.overrides) == (RECORD, EDITS)
        assert app.store.states.set_overrides(reply, {"stage": {"joined": []}})
        assert _state(app, reply).overrides == {"stage": {"joined": []}}
        assert app.store.states.set_overrides(reply, {})
        assert _state(app, reply).overrides == {}

    def test_a_message_without_a_state_takes_none(self, app: App) -> None:
        _story, (reply,) = _played(app, 1)
        assert app.store.states.set_overrides(reply, EDITS) is False
        assert app.store.states.get(reply) is None

    def test_a_second_state_at_the_message_keeps_them(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        app.store.states.set(story, reply, update=UPDATE, record=RECORD)
        app.store.states.set_overrides(reply, EDITS)
        app.store.states.set(story, reply, update={"turn": 2}, record={"scene": 2})
        state = _state(app, reply)
        assert (state.update, state.record, state.overrides) == ({"turn": 2}, {"scene": 2}, EDITS)


class TestLatest:
    """The story's state as it stands: the newest on its chain."""

    def test_the_latest_is_at_the_newest_message_with_a_state(self, app: App) -> None:
        story, replies = _played(app, 3)
        for scene, reply in enumerate(replies[:2], start=1):
            app.store.states.set(story, reply, record={"scene": scene})
        # The third reply has none yet: the state stands at the second.
        latest = _latest(app, story)
        assert (latest.message_id, latest.record) == (replies[1], {"scene": 2})

    def test_an_undone_messages_state_is_left_out_until_the_story_stands_there_again(
        self, app: App
    ) -> None:
        story, replies = _played(app, 2)
        for scene, reply in enumerate(replies, start=1):
            app.store.states.set(story, reply, record={"scene": scene})
        undone = app.head(story)
        app.play("/undo")
        assert _latest(app, story).record == {"scene": 1}
        # Resumed at the reply the undo left, its state stands again.
        app.api.stories.update(story, head=undone, expected_head=app.head(story))
        assert _latest(app, story).record == {"scene": 2}


class TestFork:
    def test_a_fork_takes_the_states_at_its_messages(self, app: App) -> None:
        # Copies under the fork's own messages, who made each kept — and
        # a state set in the copy leaves the origin's as it was.
        story, replies = _played(app, 2)
        for scene, reply in enumerate(replies, start=1):
            app.store.states.set(
                story,
                reply,
                update={"turn": scene},
                record={"scene": scene},
                provider="generic",
                model="test-model",
            )
        app.play("/fork")
        fork = app.story_id
        assert fork is not None and fork != story
        copies = [m.id for m in app.store.stories.get_messages(fork) if m.role == "assistant"]
        assert not set(copies) & set(replies)
        states = [_state(app, copy) for copy in copies]
        assert [(s.update, s.record, s.provider, s.model) for s in states] == [
            ({"turn": 1}, {"scene": 1}, "generic", "test-model"),
            ({"turn": 2}, {"scene": 2}, "generic", "test-model"),
        ]
        app.store.states.set(fork, copies[-1], record={"scene": 9})
        assert _state(app, replies[-1]).record == {"scene": 2}
        assert _latest(app, story).message_id == replies[-1]
        assert all(state.overrides == {} for state in states)

    def test_a_fork_takes_the_authors_edits_with_them(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        app.store.states.set(story, reply, update=UPDATE, record=RECORD)
        app.store.states.set_overrides(reply, EDITS)
        app.play("/fork")
        (copy,) = [
            m.id for m in app.store.stories.get_messages(app.story_id) if m.role == "assistant"
        ]
        assert _state(app, copy).overrides == EDITS
        app.store.states.set_overrides(copy, {})
        assert _state(app, reply).overrides == EDITS

    def test_a_fork_cut_earlier_leaves_the_later_states_behind(self, app: App) -> None:
        story, replies = _played(app, 2)
        for scene, reply in enumerate(replies, start=1):
            app.store.states.set(story, reply, record={"scene": scene})
        fork = app.api.stories.forks.create(story, at=replies[0]).value.id
        assert _latest(app, fork).record == {"scene": 1}
        held = [m.id for m in app.store.stories.get_messages(fork) if _has_state(app, m.id)]
        assert len(held) == 1


class TestDelete:
    def test_a_deleted_story_takes_its_states(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        app.store.states.set(story, reply, record=RECORD)
        app.store.stories.delete(story)
        assert app.store.states.get(reply) is None


class TestSealing:
    def test_the_three_texts_are_sealed_with_the_story_and_who_made_the_row_is_not(
        self, tmp_path
    ) -> None:
        # They hold the story's facts: unreadable in an encrypted
        # database's file, plain in a plain one's.
        for sealed in (True, False):
            paths = Paths.resolve(tmp_path / ("sealed" if sealed else "plain"))
            paths.ensure_tree()
            cipher = Cipher(b"k" * 32) if sealed else PlainCipher()
            store = Store.open(paths.database_file, cipher, backups_dir=paths.backups_dir)
            try:
                story = store.stories.add("A")
                said = store.stories.append(
                    story, Message(role="user", body="I go down."), after=None
                )
                store.states.set(
                    story,
                    said,
                    update=UPDATE,
                    record=RECORD,
                    provider="generic",
                    model="test-model",
                )
                store.states.set_overrides(said, EDITS)
                state = store.states.get(said)
                assert state is not None
                assert (state.update, state.record, state.overrides) == (UPDATE, RECORD, EDITS)
            finally:
                store.close()
            raw = paths.database_file.read_bytes()
            held = (b"down the stair" in raw, b"the crypt vault" in raw, b"the ossuary" in raw)
            assert held == (not sealed,) * 3
            assert b"test-model" in raw


class TestTheStateSchema:
    def test_its_outline_is_the_schemas_keys_in_its_order(self, app: App) -> None:
        properties = json.loads(
            (files("otaku.agents.supervisor") / "format" / "schema.json").read_text(
                encoding="utf-8"
            )
        )["properties"]
        outline = app.api.state_schema.get().outline
        assert list(outline) == list(properties)
        for name, node in properties.items():
            if node["type"] != "object":
                assert outline[name] is None, name
            else:
                assert outline[name] == tuple(node["properties"]), name
        # the trackers' keys are the author's items, no schema's
        assert outline["world"] == outline["characters"] == ()


class TestTheStateBox:
    """Ctrl+K at the prompt: the newest state in a box, its values
    edited where they stand, Shift+↑/↓ stepping through the messages; and
    `k` on the dossier's messages tab, the box at the message picked."""

    def test_enter_edits_a_value_where_it_stands_and_enter_saves_it(self, app: App) -> None:
        story, reply = self.stated(app)
        # a place typed lowercase is saved opening on a capital
        self.box(app, story, ENTER + WIPE + "the stair" + ENTER + ESC)
        assert _state(app, reply).overrides == {"setting": {"place": "The stair"}}
        assert _state(app, reply).record == BOXED  # as the review made it

    def test_the_day_is_written_as_the_days_passed_before_it(self, app: App) -> None:
        story, reply = self.stated(app)
        self.box(app, story, DOWN + ENTER + WIPE + "Day 5" + ENTER + ESC)
        assert _state(app, reply).overrides == {"setting": {"days_passed": 4}}

    def test_the_date_is_written_as_typed(self, app: App) -> None:
        story, reply = self.stated(app)
        self.box(app, story, DOWN * 2 + ENTER + WIPE + "early summer" + ENTER + ESC)
        assert _state(app, reply).overrides == {"setting": {"date": "early summer"}}

    def test_a_characters_item_is_edited_under_their_name(self, app: App) -> None:
        story, reply = self.stated(app)
        # the scene's four values, then Ilse's one item: no world item here
        self.box(app, story, DOWN * 4 + ENTER + WIPE + "Cut" + ENTER + ESC)
        assert _state(app, reply).overrides == {"characters": {"Ilse": {"Health": "Cut"}}}

    def test_esc_gives_the_edit_up_and_nothing_is_written(self, app: App) -> None:
        story, reply = self.stated(app)
        self.box(app, story, ENTER + WIPE + "the stair" + ESC + ESC)
        assert _state(app, reply).overrides == {}

    def test_r_takes_an_edit_back(self, app: App) -> None:
        story, reply = self.stated(app)
        app.store.states.set_overrides(reply, {"setting": {"place": "the stair", "time": "dawn"}})
        self.box(app, story, "r" + ESC)
        assert _state(app, reply).overrides == {"setting": {"time": "dawn"}}

    def test_with_no_state_it_opens_and_writes_nothing(self, app: App) -> None:
        app.play("I push the door.")
        self.box(app, app.story_id, ENTER + "x" + ENTER + ESC)
        assert app.store.states.get(app.messages[-1].id) is None

    def test_shift_up_steps_back_the_box_reading_the_state_as_it_stood_there(
        self, app: App
    ) -> None:
        story, first, second = self.two_stated(app)
        # from the newest reply to the line before it, where the first reply's state stood
        self.box(app, story, SHIFT_UP + ENTER + WIPE + "The vault" + ENTER + ESC)
        assert _state(app, first).overrides == {"setting": {"place": "The vault"}}
        assert _state(app, second).overrides == {}

    def test_a_message_before_any_state_has_nothing_to_edit(self, app: App) -> None:
        story, first, second = self.two_stated(app)
        # back to the first line, before the first reply's state
        self.box(app, story, SHIFT_UP * 3 + ENTER + "x" + ENTER + SHIFT_DOWN + ESC)
        assert _state(app, second).overrides == {}
        assert _state(app, first).overrides == {}

    def test_k_on_the_messages_tab_opens_it_at_the_message_picked(self, app: App) -> None:
        story, first, second = self.two_stated(app)
        # the list opens on the newest message: up twice to the first reply
        keys = UP * 2 + "k" + ENTER + WIPE + "The vault" + ENTER + ESC + ESC
        with contextlib.suppress(EOFError):
            run_screen(keys, lambda: screen_dossier.browse(app.api, story, "messages"))
        assert _state(app, first).overrides == {"setting": {"place": "The vault"}}
        assert _state(app, second).overrides == {}

    def test_the_lists_selection_moves_with_the_box(self, app: App) -> None:
        story, first, _ = self.two_stated(app)
        opened: list[screen_dossier.Dossier] = []

        def surface() -> object:
            dossier = screen_dossier.Dossier(app.api)
            dossier._open_dossier(story, "messages")
            opened.append(dossier)
            return dossier.run()

        with contextlib.suppress(EOFError):
            run_screen("k" + SHIFT_UP * 2 + ESC + ESC, surface)
        (dossier,) = opened
        assert dossier.msgs[dossier.turn_filtered[dossier.cursor]].id == first

    def two_stated(self, app: App) -> tuple[int, int, int]:
        """Two turns played, the supervisor off, a state written at each
        reply as a review writes one — the first's at the crypt, the
        second's at the stair; the story and the two replies."""
        story = app.ensure_story()
        app.api.stories.settings.update(story, "supervisor", enabled=False)
        app.play("I push the door.")
        first = app.messages[-1].id
        app.play("I go down.")
        second = app.messages[-1].id
        app.store.states.set(story, first, record=BOXED)
        stair = {**BOXED, "setting": {**BOXED["setting"], "place": "The stair"}}
        app.store.states.set(story, second, record=stair)
        return story, first, second

    def stated(self, app: App) -> tuple[int, int]:
        """One turn played, its supervisor off, the state at its reply
        written as a review writes one."""
        story = app.ensure_story()
        app.api.stories.settings.update(story, "supervisor", enabled=False)
        app.play("I push the door.")
        reply = app.messages[-1].id
        app.store.states.set(story, reply, record=BOXED)
        return story, reply

    def box(self, app: App, story: int | None, keys: str) -> None:
        with contextlib.suppress(EOFError):
            run_screen(keys, lambda: screen_state.show([], app.api, story))


@pytest.mark.usefixtures("quick_reviews", "dialog_unset")
class TestTheStatesTab:
    def test_it_is_there_only_while_the_config_asks_for_it(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        for shown in (False, True):
            root = tmp_path / str(shown)
            set_config(root, show_states_tab=shown)
            app = launch(root, server)
            try:
                story = app.ensure_story()
                with (
                    create_pipe_input() as pipe,
                    create_app_session(input=pipe, output=DummyOutput()),
                ):
                    dossier = screen_dossier.Dossier(app.api)
                    dossier._open_dossier(story, "messages")
                    assert ("states" in dossier.shown_tabs) is shown
            finally:
                app.close()

    def test_g_runs_a_review_at_the_reply_reading_as_its_dialog_says(self, tmp_path: Path) -> None:
        with self.shown(tmp_path) as (app, story):
            replies = self.played(app, 1)
            app.server.script = supervisor_script(place="The stair")
            # the dialog opens on its buttons: up twice to the method, the
            # other one chosen, down to the buttons, OK
            self.tab(app, story, "g" + UP + UP + RIGHT + SPACE + DOWN + DOWN + ENTER)
            asked = (
                f"submits supervisor (story {story}, message {replies[-1]}): "
                "the reader asked for it, reading short"
            )
            wait_until(lambda: asked in by(app, "orchestrator"))
            wait_for_state(
                app,
                replies[-1],
                until=lambda found: found.record["setting"]["place"] == "The stair",
            )

    def test_ticked_to_go_on_it_reviews_every_reply_after_it_in_turn(self, tmp_path: Path) -> None:
        with self.shown(tmp_path) as (app, story):
            replies = self.played(app, 2)
            app.server.script = supervisor_script(place="The stair")
            # the first reply; the checkbox ticked, OK
            self.tab(app, story, UP + "g" + UP + SPACE + DOWN + ENTER, patience=6.0)
            for reply in replies:
                wait_for_state(
                    app, reply, until=lambda found: found.record["setting"]["place"] == "The stair"
                )
            forced = [line for line in by(app, "orchestrator") if "the reader asked" in line]
            assert len(forced) == 2
            assert all(
                f"message {reply})" in line for reply, line in zip(replies, forced, strict=True)
            )

    def test_a_run_going_on_stops_at_a_review_that_fails(self, tmp_path: Path) -> None:
        with self.shown(tmp_path) as (app, story):
            replies = self.played(app, 3)
            app.server.script = failing_at_the_line("Turn number 1.")
            # the first reply; the checkbox ticked, OK
            self.tab(app, story, UP + UP + "g" + UP + SPACE + DOWN + ENTER, patience=6.0)
            forced = [line for line in by(app, "orchestrator") if "the reader asked" in line]
            assert len(forced) == 2  # none at the third reply
            assert all(
                f"message {reply})" in line for reply, line in zip(replies[:2], forced, strict=True)
            )
            assert _state(app, replies[0]).record["setting"]["place"] == "The stair"
            assert _state(app, replies[1]).record["setting"]["place"] == "The crypt"

    def test_cancel_runs_nothing(self, tmp_path: Path) -> None:
        with self.shown(tmp_path) as (app, story):
            self.played(app, 1)
            calls = len(supervisor_calls(app.server))
            self.tab(app, story, "g" + RIGHT + ENTER + ESC)
            assert len(supervisor_calls(app.server)) == calls
            assert not any("the reader asked for it" in line for line in by(app, "orchestrator"))

    def test_esc_gives_the_run_up_and_nothing_is_stored(self, tmp_path: Path) -> None:
        with self.shown(tmp_path) as (app, story):
            replies = self.played(app, 1)
            app.server.script = supervisor_script(place="The stair")
            app.server.chunk_delay = 0.3  # the review's answer takes its time
            self.tab(app, story, "g" + ENTER + ESC)
            wait_until(lambda: app.api.stories.review.get(story).status == "cancelled")
            app.server.chunk_delay = 0.0
            assert _state(app, replies[-1]).record["setting"]["place"] == "The crypt"

    @contextlib.contextmanager
    def shown(self, tmp_path: Path):  # type: ignore[no-untyped-def]
        """The app with the States tab shown, its story supervised."""
        root = tmp_path / "state"
        set_config(root, show_states_tab=True)
        server = scripted.ModelServer()
        app = launch(root, server)
        try:
            supervised(app)
            yield app, app.ensure_story()
        finally:
            app.close()
            server.close()

    def played(self, app: App, turns: int) -> list[int]:
        """`turns` played, each reply's state made; the replies."""
        for turn in range(turns):
            app.play(f"Turn number {turn}.")
            wait_for_state(app, app.messages[-1].id)
        # the job's end kept on the app's thread, a moment after its state
        wait_until(lambda: app.api.stories.review.get(app.story_id).status != "running")
        return [m.id for m in app.messages if m.role == "assistant"]

    def tab(self, app: App, story: int, keys: str, *, patience: float = 3.0) -> None:
        """The dossier opened on the States tab, the cursor on the last
        reply, `keys` typed — left open until the watchdog closes it, so a
        run is never given up by an Esc queued behind its keys."""
        with contextlib.suppress(EOFError):
            run_screen(
                keys, lambda: screen_dossier.browse(app.api, story, "states"), patience=patience
            )


def _played(app: App, turns: int) -> tuple[int, list[int]]:
    """`turns` exchanges played; the story and its replies, oldest first."""
    for turn in range(1, turns + 1):
        app.play(f"Turn number {turn}.")
    story = app.story_id
    assert story is not None
    return story, [m.id for m in app.messages if m.role == "assistant"]


def _state(app: App, message_id: int) -> State:
    """The state at a message that has one."""
    state = app.store.states.get(message_id)
    assert state is not None, f"no state at message {message_id}"
    return state


def _has_state(app: App, message_id: int) -> bool:
    return app.store.states.get(message_id) is not None


def _latest(app: App, story: int) -> State:
    """The newest state on the story's chain, where it has one."""
    state = app.store.states.get_latest(story, app.store.stories.get_messages_ids(story))
    assert state is not None, "no state on the chain"
    return state


def failing_at_the_line(line: str):  # type: ignore[no-untyped-def]
    """The supervisor answered with prose where the messages it is asked
    about open at `line` — the one after the state it is shown, whichever
    way it reads — else with the stair as its place."""
    answered = supervisor_script(place="The stair")

    def script(body: dict) -> str:  # type: ignore[type-arg]
        texts = [scripted.content_text(m) for m in body.get("messages") or []]
        if any('"setting"' in text and text.endswith(line) for text in texts):
            return "garbled"
        return answered(body)

    return script


@pytest.fixture
def dialog_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    """The States tab's dialog as a launch finds it: what an earlier test
    set it to is kept while the process runs."""
    monkeypatch.setattr(states_tab, "_CHOSEN", states_tab._Chosen())
