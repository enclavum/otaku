"""A story's tracks: what the supervisor tracked at each message, as the
store keeps them — the model's answer and the story's state there, one
track to a message, a state merged into by its keys, the newest on the
story's chain, an undone message's left out until the story stands there
again, a fork's copies, a deleted story's gone with it, and the two
texts sealed with the story. No pass writes a track yet: these write
them through the store, as the supervisor will.
"""

import pytest

from otaku.backend.app.paths import Paths
from otaku.encryption import Cipher, PlainCipher
from otaku.store import Store
from otaku.store.schema import Message, Track
from scenarios.support.harness import App

ANSWER = {"moved": "down the stair", "left": ["Ilse"]}
STATE = {"place": "the crypt vault", "cast": ["Мара"], "scene": 2}


class TestTracks:
    def test_a_track_keeps_what_was_answered_and_the_state_as_given(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        made = app.store.tracks.add(
            story, reply, answer=ANSWER, state=STATE, provider="generic", model="test-model"
        )
        track = app.store.tracks.get(reply)
        assert track is not None
        assert (track.id, track.message_id) == (made, reply)
        assert (track.answer, track.state) == (ANSWER, STATE)
        assert (track.provider, track.model) == ("generic", "test-model")

    def test_a_state_no_model_answered_for_has_no_answer(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        app.store.tracks.add(story, reply, state=STATE)
        track = app.store.tracks.get(reply)
        assert track is not None
        assert (track.answer, track.state) == (None, STATE)
        assert (track.provider, track.model) == (None, None)

    def test_a_message_not_tracked_has_none(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        assert app.store.tracks.get(reply) is None
        assert app.store.tracks.get_latest(story, app.store.stories.get_messages_ids(story)) is None

    def test_a_message_has_one_track_and_a_second_takes_its_place(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        first = app.store.tracks.add(
            story, reply, answer=ANSWER, state=STATE, provider="generic", model="one"
        )
        again = app.store.tracks.add(
            story, reply, state={"place": "the stair"}, provider="generic", model="another"
        )
        track = app.store.tracks.get(reply)
        assert track is not None and again == first == track.id
        assert (track.answer, track.state, track.model) == (None, {"place": "the stair"}, "another")

    def test_a_merge_replaces_its_keys_and_keeps_every_other(self, app: App) -> None:
        # The reader's fix: what the model answered stands as it was, and
        # so does who made the row.
        story, (reply,) = _played(app, 1)
        app.store.tracks.add(
            story, reply, answer=ANSWER, state=STATE, provider="generic", model="test-model"
        )
        app.store.tracks.update_state(reply, {"place": "the stair", "hour": "dusk"})
        track = app.store.tracks.get(reply)
        assert track is not None
        assert track.state == {**STATE, "place": "the stair", "hour": "dusk"}
        assert (track.answer, track.provider, track.model) == (ANSWER, "generic", "test-model")

    def test_a_merge_into_no_track_is_refused(self, app: App) -> None:
        _, (reply,) = _played(app, 1)
        with pytest.raises(ValueError):
            app.store.tracks.update_state(reply, {"place": "the stair"})
        assert app.store.tracks.get(reply) is None


class TestLatest:
    """The story's state as it stands: the newest track on its chain."""

    def test_the_latest_is_at_the_newest_message_tracked(self, app: App) -> None:
        story, replies = _played(app, 3)
        for scene, reply in enumerate(replies[:2], start=1):
            app.store.tracks.add(story, reply, state={"scene": scene})
        # The third reply is not tracked yet: the state stands at the second.
        latest = _latest(app, story)
        assert (latest.message_id, latest.state) == (replies[1], {"scene": 2})

    def test_an_undone_messages_track_is_left_out_until_the_story_stands_there_again(
        self, app: App
    ) -> None:
        story, replies = _played(app, 2)
        for scene, reply in enumerate(replies, start=1):
            app.store.tracks.add(story, reply, state={"scene": scene})
        undone = app.head(story)
        app.play("/undo")
        assert _latest(app, story).state == {"scene": 1}
        # Resumed at the reply the undo left, its track stands again.
        app.api.stories.update(story, head=undone, expected_head=app.head(story))
        assert _latest(app, story).state == {"scene": 2}


class TestFork:
    def test_a_fork_takes_the_tracks_at_its_messages(self, app: App) -> None:
        # Copies under the fork's own messages, who made each kept — and
        # a fix in the copy leaves the origin's as it was.
        story, replies = _played(app, 2)
        for scene, reply in enumerate(replies, start=1):
            app.store.tracks.add(
                story,
                reply,
                answer={"turn": scene},
                state={"scene": scene},
                provider="generic",
                model="test-model",
            )
        app.play("/fork")
        fork = app.story_id
        assert fork is not None and fork != story
        copies = [m.id for m in app.store.stories.get_messages(fork) if m.role == "assistant"]
        assert not set(copies) & set(replies)
        tracks = [_track(app, copy) for copy in copies]
        assert [(t.answer, t.state, t.provider, t.model) for t in tracks] == [
            ({"turn": 1}, {"scene": 1}, "generic", "test-model"),
            ({"turn": 2}, {"scene": 2}, "generic", "test-model"),
        ]
        app.store.tracks.update_state(copies[-1], {"scene": 9})
        assert _track(app, replies[-1]).state == {"scene": 2}
        assert _latest(app, story).message_id == replies[-1]

    def test_a_fork_cut_earlier_leaves_the_later_tracks_behind(self, app: App) -> None:
        story, replies = _played(app, 2)
        for scene, reply in enumerate(replies, start=1):
            app.store.tracks.add(story, reply, state={"scene": scene})
        fork = app.api.stories.forks.create(story, at=replies[0]).value.id
        assert _latest(app, fork).state == {"scene": 1}
        tracked = [m.id for m in app.store.stories.get_messages(fork) if _tracked(app, m.id)]
        assert len(tracked) == 1


class TestDelete:
    def test_a_deleted_story_takes_its_tracks(self, app: App) -> None:
        story, (reply,) = _played(app, 1)
        app.store.tracks.add(story, reply, state=STATE)
        app.store.stories.delete(story)
        assert app.store.tracks.get(reply) is None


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
                store.tracks.add(
                    story, said, answer=ANSWER, state=STATE, provider="generic", model="test-model"
                )
                track = store.tracks.get(said)
                assert track is not None and (track.answer, track.state) == (ANSWER, STATE)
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


def _track(app: App, message_id: int) -> Track:
    """The track at a message that has one."""
    track = app.store.tracks.get(message_id)
    assert track is not None, f"no track at message {message_id}"
    return track


def _tracked(app: App, message_id: int) -> bool:
    return app.store.tracks.get(message_id) is not None


def _latest(app: App, story: int) -> Track:
    """The newest track on the story's chain, where it has one."""
    track = app.store.tracks.get_latest(story, app.store.stories.get_messages_ids(story))
    assert track is not None, "nothing tracked on the chain"
    return track
