"""A story's states: what the supervisor made of the story at each
message, as the store keeps them — the update the model reported and the
record of the state there, one state to a message, a second taking its
place, the newest on the story's chain, an undone message's left out
until the story stands there again, a fork's copies, a deleted story's
gone with it, and the two texts sealed with the story — written through
the store, as the supervisor writes them.
"""

from otaku.backend.app.paths import Paths
from otaku.encryption import Cipher, PlainCipher
from otaku.store import Store
from otaku.store.schema import Message, State
from scenarios.support.harness import App

UPDATE = {"stage": {"left": ["Ilse"]}, "setting": {"place": "down the stair"}}
RECORD = {"setting": {"place": "the crypt vault"}, "stage": {"characters": ["Мара"]}}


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
    def test_the_two_texts_are_sealed_with_the_story_and_who_made_the_row_is_not(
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
                state = store.states.get(said)
                assert state is not None and (state.update, state.record) == (UPDATE, RECORD)
            finally:
                store.close()
            raw = paths.database_file.read_bytes()
            assert (b"down the stair" in raw, b"the crypt vault" in raw) == (not sealed,) * 2
            assert b"test-model" in raw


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
