"""The story's background agents, played against the real app: what the
orchestrator decides and writes down, the user's own calls coming first,
and the supervisor following a story after each reply.

The orchestrator submits every job with the reason it was asked for,
writes what follows a job's end — the warm-up after a pass that closed a
scene — and what it cancels or drops: a turn's start — a line or a
regenerate — cancels every warm-up not ended, an undo or a revert drops
the story's waiting jobs, a deletion stops its running one too, so
nothing is written for a story gone. What fails in submitting a turn's
jobs, or in following a job's end, is filed in the error log, and the
turn and the app go on. Each line of the agents log reads
`<time> - <source> - <LEVEL> - <message>`, the source padded.

A pass a landed reply asks for is deferred until the user is idle —
quiet for the idle time, typing putting it off — and runs only where
the story's extractor is on; a forced pass runs whatever it says, and a
story's warm-up runs only while its switch is on. The reader's turn,
dictation and a card written from its pictures are user calls: a pass
in flight on their engine stops, is put back, and runs once the call
ends — a forced pass forced still, though the turn's own pass replaced
it. A forced pass asked while a turn's pass runs follows it. The story's
newest pass, forced or automatic, is read and given up through its
extraction.

The warm-up at a turn's end is sent only where the next request
summarizes a scene this one sent verbatim, and is that request up to
the reader's line; after a pass, nothing follows one that asked the
turns' model and closed nothing, nor one before any turn this launch.

The supervisor reads the whole story until the story says otherwise
(`full`): a turn that ended clean has it review the story over the
turn's own request, cut where its new messages begin, its question
appended, and the update it answers applied to the record, stored as the
state at the reply; a reply cut midway is left to the next turn's
review; a review the next turn interrupts is put back and runs before
the newer one; a question that does not fit the context is skipped, not
sent; a section switched off is not asked; a question to the author is
answered by asking again with the answer beside, three times at most
over the same messages; the author's answers, the author's tracker items
and the names to choose from ride the rules. The reader may force a
review at a message — going on from the last review's request where it
reaches the state this one starts from, else over the story assembled
again — read until done, or given up; the story's state is read as it
stands, or at a message.
"""

import json
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from otaku.agents.supervisor.job import SupervisorMode
from otaku.backend.api import ModelRef, ModelRole
from otaku.backend.errors import Conflict, Invalid, NotFound
from otaku.backend.story.agents import AgentOrchestrator
from otaku.backend.story.state import services as story_state
from otaku.backend.story.state.services import get_open_question
from scenarios.api.library.test_cards import CARD, CAT
from scenarios.api.story.test_lore import finished, remembered
from scenarios.support import server as scripted
from scenarios.support.harness import App, launch, set_config, set_config_provider

# How long a scenario waits on the agents' thread before calling it stuck.
PATIENCE = 10.0
# What the reader said, as a recording: a WAV's opening, which is all the
# scripted engine reads.
RECORDING = b"RIFF\x00\x00\x00\x00WAVEfmt "
# A line of the agents log.
LINE = re.compile(
    r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) - (\S.{11}) - (INFO   |WARNING|ERROR  ) - (.*)$"
)


class TestTheLog:
    def test_every_line_stands_in_columns(self, app: App) -> None:
        for i in range(3):
            app.play(f"Turn number {i}.")
        app.play("/extract")
        lines = agents_log(app)
        assert lines
        for line in lines:
            assert LINE.match(line), line

    def test_a_forced_pass_and_what_follows_it_are_written_with_their_reasons(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            story = remembered(app)
            wait_until(lambda: said(app, "warm-up", f"finished (story {story})"))
            orchestrator = by(app, "orchestrator")
            assert f"submits extractor (story {story}): the reader forced a pass" in orchestrator
            assert (
                f"after extractor (story {story}): submits warm-up (story {story}) "
                "— the pass closed a scene"
            ) in orchestrator
        finally:
            app.close()


class TestCancelAndDrop:
    def test_a_turns_start_cancels_a_warm_up_still_going(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            for i in range(3):
                app.play(f"Turn number {i}.")
            server.chunk_delay = 0.3  # the warm-up's one token takes its time
            app.play("/extract")
            story = app.story_id
            wait_until(lambda: said(app, "warm-up", f"started (story {story})"))
            server.chunk_delay = 0.0
            app.play("And on.")
            wait_until(lambda: said(app, "warm-up", f"finished (story {story}): cancelled"))
            assert f"cancels 1 warm-up job(s): a turn began (story {story})" in by(
                app, "orchestrator"
            )
            # stopped for good: nothing warmed after the turn's own request
            turn = server.requests.index(scripted.chat_request(server, "And on."))
            time.sleep(0.3)
            assert not [r for r in server.requests[turn:] if r.get("max_tokens") == 1]
        finally:
            app.close()

    def test_an_undo_drops_the_storys_waiting_pass_and_says_so(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, idle_seconds=3600)  # the turn's pass waits for quiet
        app = launch(root, server)
        try:
            app.play("I push the door.")
            story = app.story_id
            wait_until(lambda: said(app, "extractor", f"submitted (story {story})"))
            app.play("/undo")
            wait_until(lambda: said(app, "extractor", f"dropped (story {story})"))
            assert dropped(app, story, "pending job(s)", "an undo")
        finally:
            app.close()

    def test_a_regenerate_cancels_a_warm_up_still_going(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            for i in range(3):
                app.play(f"Turn number {i}.")
            server.chunk_delay = 0.3  # the warm-up's one token takes its time
            app.play("/extract")
            story = app.story_id
            wait_until(lambda: said(app, "warm-up", f"started (story {story})"))
            server.chunk_delay = 0.0
            app.play("/regen")
            wait_until(lambda: said(app, "warm-up", f"finished (story {story}): cancelled"))
            assert f"cancels 1 warm-up job(s): a turn began (story {story})" in by(
                app, "orchestrator"
            )
        finally:
            app.close()

    def test_a_revert_drops_the_storys_waiting_pass_and_says_so(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, idle_seconds=3600)  # the turn's pass waits for quiet
        app = launch(root, server)
        try:
            app.play("I push the door.")
            app.play("/regen")  # its own pass waiting
            story = app.story_id
            app.play("/revert")
            wait_until(lambda: said(app, "extractor", f"dropped (story {story})"))
            assert dropped(app, story, "pending job(s)", "a revert")
        finally:
            app.close()


class TestADeletedStory:
    def test_its_waiting_jobs_are_dropped(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, idle_seconds=3600)  # the turn's pass waits for quiet
        app = launch(root, server)
        try:
            app.play("I push the door.")
            story = app.story_id
            wait_until(lambda: said(app, "extractor", f"submitted (story {story})"))
            app.api.stories.delete(story)
            assert said(app, "extractor", f"dropped (story {story})")
            assert dropped(app, story, "job(s)", "the story was deleted")
        finally:
            app.close()

    def test_its_running_job_is_stopped_and_writes_nothing(self, app: App) -> None:
        supervised(app)
        app.server.chunk_delay = 0.3  # the supervisor's answer takes its time
        app.play("I push the door.")
        reply, story = app.messages[-1], app.story_id
        wait_until(lambda: said(app, "supervisor", f"started (story {story}"))
        app.api.stories.delete(story)
        wait_until(lambda: said(app, "supervisor", f"finished (story {story}"))
        app.server.chunk_delay = 0.0
        assert said(app, "supervisor", f"cancelled (story {story}")
        assert app.store.states.get(reply.id) is None
        assert errors_filed(app) == ""  # no write for a story gone


class TestATurnsEnd:
    def test_a_failure_submitting_its_jobs_is_filed_and_the_turn_ends_as_ever(
        self, app: App, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(AgentOrchestrator, "on_turn_ended", broken)
        app.play("I push the door.")
        assert [m.body for m in app.messages] == ["I push the door.", scripted.CHAT_REPLY]
        filed = errors_filed(app)
        assert filed.count("=" * 120) == 1 and "agents at a turn's end" in filed

    def test_a_reply_cut_midway_has_its_pass_but_no_supervisor_call(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, idle_seconds=3600)  # the pass waits for quiet
        app = launch(root, server)
        try:
            supervised(app)
            server.fail_after = 1  # the reply's stream hangs up after its first piece
            app.play("I push the door.")
            server.fail_after = None
            story = app.story_id
            orchestrator = by(app, "orchestrator")
            assert f"submits extractor (story {story}): a reply landed" in orchestrator
            assert not any("supervisor" in line for line in orchestrator)
            assert supervisor_calls(server) == []
        finally:
            app.close()


class TestFollowUps:
    def test_a_follow_up_that_fails_is_filed_and_the_app_goes_on(
        self, app: App, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(AgentOrchestrator, "_on_extractor_ended", broken)
        remembered(app)
        wait_until(lambda: "agents follow-up" in errors_filed(app))
        app.play("And on.")
        assert app.messages[-1].body == scripted.CHAT_REPLY


class TestUserCallsComeFirst:
    def test_a_pass_in_flight_gives_way_to_a_turn_and_runs_after_it_forced_still(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, idle_seconds=3600)  # a pass not forced waits an hour
        app = launch(root, server)
        try:
            story = pass_in_flight(app)
            app.play("And on.")
            server.chunk_delay = 0.0
            assert finished(app, story).status == "done"
            assert f"preempted (story {story}): a user call" in by(app, "extractor")
            # the pass's request cut, the turn's sent, then the pass's again
            asked = [at for at, body in enumerate(server.requests) if is_analyst(body)]
            turn = server.requests.index(scripted.chat_request(server, "And on."))
            assert len(asked) == 2 and asked[0] < turn < asked[1]
            # forced: closed right up to the turn's reply
            ids = app.store.stories.get_messages_ids(story)
            assert app.store.scenes.get_current_ends(story, ids)[-1] == ids[-1]
        finally:
            app.close()

    def test_a_pass_in_flight_gives_way_to_dictation_on_its_engine(self, tmp_path: Path) -> None:
        server = scripted.ModelServer(models=("test-model", "stt"))
        server.status = True
        server.types = {"test-model": "llm", "stt": "audio_stt"}
        root = tmp_path / "state"
        set_config_provider(root, server, name="omlx")
        app = launch(root, server, spec="omlx/test-model")
        try:
            app.api.app.update(models={ModelRole.DICTATION: ModelRef("omlx", "stt")})
            story = pass_in_flight(app)
            app.api.app.dictation.create(audio=RECORDING, audio_format="wav")
            server.chunk_delay = 0.0
            assert finished(app, story).status == "done"
            assert f"preempted (story {story}): a user call" in by(app, "extractor")
            assert len([body for body in server.requests if is_analyst(body)]) == 2
        finally:
            app.close()
            server.close()

    def test_a_pass_in_flight_gives_way_to_a_card_written_from_its_pictures(
        self, tmp_path: Path
    ) -> None:
        server = scripted.ModelServer()
        server.window = 8192
        server.props = {"modalities": {"vision": True, "audio": False}}
        server.script = card_answer
        root = tmp_path / "state"
        set_config_provider(root, server, name="llamacpp")
        app = launch(root, server, spec="llamacpp/test-model")
        try:
            story = pass_in_flight(app)
            card = app.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg").value.card
            app.api.cards.generation.create(card.id)
            server.chunk_delay = 0.0
            assert finished(app, story).status == "done"
            assert f"preempted (story {story}): a user call" in by(app, "extractor")
            assert len([body for body in server.requests if is_analyst(body)]) == 2
        finally:
            app.close()
            server.close()


class TestTheExtraction:
    def test_a_forced_pass_asked_while_a_turns_pass_runs_follows_it(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        # Gates shrunk so the turns' own pass closes a scene, asking the model.
        root = tmp_path / "state"
        set_config(
            root, settle_messages=0, scene_min_chars=10, scene_min_messages=2, idle_seconds=1.0
        )
        app = launch(root, server)
        release = threading.Event()

        def holding(body: dict[str, Any]) -> str:
            if is_analyst(body):
                release.wait(PATIENCE)  # the turns' pass stays at the model
            return scripted.default_script(body)

        try:
            server.script = holding
            for i in range(3):
                app.play(f"Turn number {i}.")
            story = app.story_id
            wait_until(lambda: any(is_analyst(body) for body in server.requests))
            app.api.stories.extraction.create(story)
            release.set()
            assert finished(app, story).status == "done"
            started = [line for line in by(app, "extractor") if line.startswith("started")]
            assert len(started) == 2
            assert f"submits extractor (story {story}): the reader forced a pass" in by(
                app, "orchestrator"
            )
        finally:
            release.set()
            app.close()

    def test_a_turns_pass_waiting_is_read_and_given_up(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, idle_seconds=3600)  # the turn's pass waits for quiet
        app = launch(root, server)
        try:
            app.play("I push the door.")
            story = app.story_id
            assert app.api.stories.extraction.get(story).status == "running"
            app.api.stories.extraction.delete(story)
            assert app.api.stories.extraction.get(story).status == "cancelled"
            with pytest.raises(Conflict):
                app.api.stories.extraction.delete(story)  # none waits or runs
        finally:
            app.close()

    def test_a_story_with_no_pass_this_launch_has_none(self, app: App) -> None:
        story = app.ensure_story()
        with pytest.raises(NotFound):
            app.api.stories.extraction.get(story)


class TestSupervisor:
    def test_it_reads_the_whole_story_until_the_story_says_otherwise(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        off = {"mode": SupervisorMode.OFF}
        app.api.stories.settings.update(app.ensure_story(), "supervisor", values=off)
        app.play("I go down.")
        time.sleep(0.3)
        assert len(supervisor_calls(app.server)) == 1
        assert app.store.states.get(app.messages[-1].id) is None

    def test_a_clean_turn_has_the_state_stored_at_its_reply(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        state = wait_for_state(app, app.messages[-1].id)
        assert state.record["setting"]["place"] == "the crypt"
        assert state.record["stage"]["characters"] == ["Ilse"]
        assert state.update is not None and state.update["stage"] == {"characters": ["Ilse"]}
        assert (state.provider, state.model) == ("generic", "test-model")
        submitted = f"submits supervisor (story {app.story_id}"
        assert any(line.startswith(submitted) for line in by(app, "orchestrator"))

    def test_its_review_is_the_turns_request_cut_where_the_new_messages_begin(
        self, app: App
    ) -> None:
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        app.play("I go down.")
        second = app.messages[-1]
        wait_for_state(app, second.id)
        turn = scripted.chat_request(app.server, "I go down.")
        (_, call) = supervisor_calls(app.server)
        # the turn's own request up to its newest line, then one question
        assert call["messages"][:-1] == turn["messages"][:-1]
        question = scripted.content_text(call["messages"][-1])
        # it quotes what is new since the record — the line and the reply
        assert "I go down." in question and second.body in question
        assert "I push the door." not in question
        # and the record it is asked against
        assert '"place": "the crypt"' in question
        assert (call["temperature"], call["max_tokens"]) == (0, 1024)

    def test_a_section_switched_off_is_not_asked(self, app: App) -> None:
        supervised(app)
        sections = {"sections": {"conversation": False, "illustrator": False}}
        app.api.stories.settings.update(app.ensure_story(), "supervisor", values=sections)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        (call,) = supervisor_calls(app.server)
        question = scripted.content_text(call["messages"][-1])
        assert '"setting"' in question
        assert '"conversation"' not in question and '"illustrator"' not in question

    def test_a_question_that_does_not_fit_the_context_is_skipped(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        server.status = True  # omlx's status: the engine states the window loaded
        root = tmp_path / "state"
        set_config_provider(root, server, name="omlx")
        app = launch(root, server, spec="omlx/test-model")
        try:
            # room for the turn and its reply, never for a question beside
            supervised(app, rules="Report every change to the scene. " * 40)
            app.api.settings.update(context_limit=1100)
            app.play("I push the door.")
            wait_until(lambda: said(app, "supervisor", "finished"))
            assert supervisor_calls(server) == []
            assert app.store.states.get(app.messages[-1].id) is None
            status = app.api.app.status.get().agents["supervisor"]
            assert status.state.value == "error"
            assert any(level == "WARNING" for _, level, _ in parsed(app, "supervisor"))
        finally:
            app.close()

    def test_the_authors_answer_asks_again_with_the_answer_beside(self, app: App) -> None:
        supervised(app, question="Who holds the key?")
        app.play("I push the door.")
        reply = app.messages[-1]
        wait_for_state(app, reply.id)
        story = app.story_id
        assert app.backend.run(lambda: get_open_question(app.backend, story)) == (
            "Who holds the key?"
        )
        app.server.script = supervisor_script()  # no question this time
        status, _ = app.backend.run(
            lambda: story_state.answer_question(app.backend, story, "Ilse does.")
        )
        assert status.state.value == "running"
        wait_until(lambda: len(supervisor_calls(app.server)) == 2)
        asked_again = scripted.content_text(supervisor_calls(app.server)[1]["messages"][-1])
        assert "Who holds the key?" in asked_again and "Ilse does." in asked_again
        state = wait_for_state(
            app, reply.id, until=lambda found: "clarifications" in (found.update or {})
        )
        assert state.update["clarifications"] == [
            {"question": "Who holds the key?", "answer": "Ilse does."}
        ]
        assert app.backend.run(lambda: get_open_question(app.backend, story)) == ""

    def test_the_authors_items_and_the_names_to_choose_from_ride_the_rules(self, app: App) -> None:
        supervised(app)
        items = {"story_trackers": "The brass key"}
        app.api.stories.settings.update(app.ensure_story(), "supervisor", values=items)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        app.play("I go down.")
        wait_for_state(app, app.messages[-1].id)
        first, second = (
            scripted.content_text(call["messages"][-1]) for call in supervisor_calls(app.server)
        )
        assert "Item: The brass key" in first
        # whoever the first review put on stage is a name the next chooses from
        assert "Name: Ilse" not in first and "Name: Ilse" in second

    def test_its_review_goes_out_at_the_turns_thinking_level(self, app: App) -> None:
        app.play("/set think high")
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        turn = scripted.chat_request(app.server, "I push the door.")
        (call,) = supervisor_calls(app.server)
        # the level's knobs, rendered into the prompt by the chat template:
        # sent alike, or the engine reads another text and its cache is lost
        knobs = ("reasoning_effort", "chat_template_kwargs")
        assert turn["reasoning_effort"] == "high"
        assert {key: call.get(key) for key in knobs} == {key: turn[key] for key in knobs}
        # a review that thinks has room to, beside its answer
        assert call["max_tokens"] == 1024 + 2048

    def test_an_answer_is_refused_with_no_question_open_or_nothing_said(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        story = app.story_id
        with pytest.raises(Conflict):
            app.backend.run(lambda: story_state.answer_question(app.backend, story, "Ilse."))
        app.server.script = supervisor_script("Who holds the key?")
        app.play("I go down.")
        wait_for_state(app, app.messages[-1].id)
        with pytest.raises(Invalid):
            app.backend.run(lambda: story_state.answer_question(app.backend, story, "  "))

    def test_a_question_stays_open_only_while_the_story_stands_where_it_was_asked(
        self, app: App
    ) -> None:
        supervised(app, question="Who holds the key?")
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        story = app.story_id
        app.server.script = scripted.default_script  # the supervisor's next review fails
        app.play("I go down.")
        assert app.backend.run(lambda: get_open_question(app.backend, story)) == ""

    def test_the_review_answered_reads_as_it_stands(self, app: App) -> None:
        supervised(app, question="Who holds the key?")
        app.play("I push the door.")
        reply = app.messages[-1]
        wait_for_state(app, reply.id)
        story = app.story_id
        app.server.script = supervisor_script()
        status, _ = app.backend.run(
            lambda: story_state.answer_question(app.backend, story, "Ilse does.")
        )
        assert (status.state.value, status.report) == ("running", None)
        wait_until(lambda: app.api.stories.review.get(story).status == "done")
        assert app.api.stories.review.get(story).report
        state = app.store.states.get(reply.id)
        assert state is not None and "clarifications" in (state.update or {})

    def test_the_author_is_asked_three_times_at_most_over_the_same_messages(self, app: App) -> None:
        supervised(app, question="Who holds the key?")  # asked again after every answer
        app.play("I push the door.")
        reply = app.messages[-1]
        wait_for_state(app, reply.id)
        story = app.story_id

        def open_question() -> str:
            return app.backend.run(lambda: get_open_question(app.backend, story))

        for answered in (1, 2, 3):
            assert open_question() == "Who holds the key?"
            app.backend.run(lambda: story_state.answer_question(app.backend, story, "Ilse."))
            wait_for_state(
                app,
                reply.id,
                until=lambda found, n=answered: (
                    len((found.update or {}).get("clarifications", [])) == n
                ),
            )
            # the job's end kept on the app's thread, a moment after its state
            wait_until(lambda: app.api.stories.review.get(story).status == "done")
            time.sleep(0.1)
        assert open_question() == ""
        with pytest.raises(Conflict):
            app.backend.run(lambda: story_state.answer_question(app.backend, story, "Ilse."))

    def test_a_review_the_next_turn_interrupts_is_put_back_and_runs_first(self, app: App) -> None:
        supervised(app)
        app.server.chunk_delay = 0.2  # the supervisor's answer takes its time
        app.play("I push the door.")
        first, story = app.messages[-1], app.story_id
        wait_until(lambda: said(app, "supervisor", f"started (story {story}, message {first.id})"))
        app.play("I go down.")
        app.server.chunk_delay = 0.0
        second = app.messages[-1]
        wait_for_state(app, second.id)
        assert app.store.states.get(first.id) is not None
        lines = by(app, "supervisor")
        assert f"preempted (story {story}, message {first.id}): a user call" in lines
        ended = [line for line in lines if line.startswith("finished")]
        assert ended[0].startswith(f"finished (story {story}, message {first.id})")
        assert ended[1].startswith(f"finished (story {story}, message {second.id})")


class TestTheReadersReview:
    def test_one_at_the_newest_reply_goes_on_from_the_last_reviews_request(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        app.play("I go down.")
        newest, story = app.messages[-1], app.story_id
        wait_for_state(app, newest.id)
        app.server.script = supervisor_script(place="the stair")
        started = app.api.stories.review.create(story, message_id=newest.id)
        assert started.value.status == "running" and started.notice
        state = wait_for_state(
            app, newest.id, until=lambda found: found.record["setting"]["place"] == "the stair"
        )
        assert state.record["stage"]["characters"] == ["Ilse"]
        wait_until(lambda: app.api.stories.review.get(story).status == "done")
        asked = f"submits supervisor (story {story}, message {newest.id}): the reader asked for it"
        assert any(
            line.startswith(asked) and "on from the last" in line
            for line in by(app, "orchestrator")
        )
        automatic, forced = supervisor_calls(app.server)[1:]
        assert forced["messages"][:-1] == automatic["messages"][:-1]

    def test_one_at_an_earlier_reply_goes_over_the_story_up_to_it_assembled_again(
        self, app: App
    ) -> None:
        supervised(app)
        app.play("I push the door.")
        first = app.messages[-1]
        wait_for_state(app, first.id)
        app.play("I go down.")
        wait_for_state(app, app.messages[-1].id)
        story = app.story_id
        app.api.stories.review.create(story, message_id=first.id)
        wait_until(lambda: app.api.stories.review.get(story).status == "done")
        assert any(line.endswith("the story assembled again") for line in by(app, "orchestrator"))
        forced = supervisor_calls(app.server)[-1]
        sent = " ".join(scripted.content_text(message) for message in forced["messages"])
        assert "I push the door." in sent and "I go down." not in sent

    def test_it_is_refused_while_one_runs_off_the_chain_and_with_the_supervisor_off(
        self, app: App
    ) -> None:
        supervised(app)
        app.server.chunk_delay = 0.3  # the supervisor's answer takes its time
        app.play("I push the door.")
        reply, story = app.messages[-1], app.story_id
        wait_until(lambda: said(app, "supervisor", f"started (story {story}"))
        with pytest.raises(Conflict):
            app.api.stories.review.create(story, message_id=reply.id)
        app.server.chunk_delay = 0.0
        wait_until(lambda: app.api.stories.review.get(story).status != "running")
        with pytest.raises(NotFound):
            app.api.stories.review.create(story, message_id=10_000)
        off = {"mode": SupervisorMode.OFF}
        app.api.stories.settings.update(story, "supervisor", values=off)
        with pytest.raises(Conflict):
            app.api.stories.review.create(story, message_id=reply.id)

    def test_it_is_given_up_and_stores_nothing(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        reply, story = app.messages[-1], app.story_id
        wait_for_state(app, reply.id)
        app.server.script = supervisor_script(place="the stair")
        app.server.chunk_delay = 0.3  # the supervisor's answer takes its time
        app.api.stories.review.create(story, message_id=reply.id)
        wait_until(lambda: len(supervisor_calls(app.server)) == 2)
        app.api.stories.review.delete(story)
        app.server.chunk_delay = 0.0
        wait_until(lambda: app.api.stories.review.get(story).status == "cancelled")
        state = app.store.states.get(reply.id)
        assert state is not None and state.record["setting"]["place"] == "the crypt"
        with pytest.raises(Conflict):
            app.api.stories.review.delete(story)  # none waits or runs


class TestTheStoryState:
    def test_none_until_the_supervisor_made_one(self, app: App) -> None:
        story = app.ensure_story()
        off = {"mode": SupervisorMode.OFF}
        app.api.stories.settings.update(story, "supervisor", values=off)
        app.play("I push the door.")
        with pytest.raises(NotFound):
            app.api.stories.state.get(story)

    def test_the_newest_on_the_chain_or_the_one_at_a_message(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        first = app.messages[-1]
        wait_for_state(app, first.id)
        app.server.script = supervisor_script(place="the stair")
        app.play("I go down.")
        second, story = app.messages[-1], app.story_id
        wait_for_state(app, second.id)
        newest = app.api.stories.state.get(story)
        assert (newest.message_id, newest.record["setting"]["place"]) == (second.id, "the stair")
        earlier = app.api.stories.state.get(story, message_id=first.id)
        assert (earlier.message_id, earlier.record["setting"]["place"]) == (first.id, "the crypt")

    def test_a_story_not_there_and_a_message_not_its_are_not_found(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        story = app.story_id
        wait_for_state(app, app.messages[-1].id)
        with pytest.raises(NotFound):
            app.api.stories.state.get(10_000)
        with pytest.raises(NotFound):
            app.api.stories.state.get(story, message_id=10_000)


class TestTheAgentsSwitches:
    def test_a_story_with_its_extractor_off_has_no_pass_of_its_own_but_a_forced_one(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, idle_seconds=3600)  # a turn's pass would wait for quiet
        app = launch(root, server)
        try:
            story = app.ensure_story()
            app.api.stories.settings.update(story, "extractor", enabled=False)
            app.play("I push the door.")
            submitted = f"submits extractor (story {story})"
            assert not any(line.startswith(submitted) for line in by(app, "orchestrator"))
            app.play("/extract")  # a forced pass runs whatever the switch says
            forced = f"submits extractor (story {story}): the reader forced a pass"
            wait_until(lambda: forced in by(app, "orchestrator"))
        finally:
            app.close()

    def test_a_story_with_its_warm_up_off_is_not_warmed(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            for i in range(3):
                app.play(f"Turn number {i}.")
            story = app.story_id
            assert story is not None
            app.api.stories.settings.update(story, "warm_up", enabled=False)
            app.play("/extract")
            wait_until(lambda: said(app, "orchestrator", f"after extractor (story {story})"))
            assert (
                f"after extractor (story {story}): nothing follows — the story's warm-up is off"
            ) in by(app, "orchestrator")
            assert not [body for body in server.requests if body.get("max_tokens") == 1]
        finally:
            app.close()


class TestTheUserGoingIdle:
    def test_a_turns_pass_waits_until_the_user_has_been_quiet_typing_putting_it_off(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, idle_seconds=0.6)
        app = launch(root, server)
        try:
            app.play("I push the door.")
            story = app.story_id
            wait_until(lambda: said(app, "extractor", f"submitted (story {story}): deferred"))
            for _ in range(4):  # typing, for longer than the idle time
                time.sleep(0.3)
                app.backend.note_typing()
                assert not said(app, "extractor", f"started (story {story})")
            wait_until(lambda: said(app, "extractor", f"started (story {story})"))
            assert "releases 1 deferred job(s): the user is idle" in by(app, "orchestrator")
        finally:
            app.close()


class TestWarmUpAtATurnsEnd:
    def test_a_turn_whose_next_request_summarizes_another_scene_warms_it(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, head_messages=1, min_tail_messages=2)
        set_config_provider(root, server, name="llamacpp")
        app = launch(root, server, spec="llamacpp/test-model")
        try:
            story = remembered(app)  # a scene closed right up to the last message
            app.play("We continue.")
            wait_until(
                lambda: any(
                    "the next request summarizes a scene the last one sent verbatim" in message
                    for message in by(app, "orchestrator")
                )
            )
            assert said(app, "orchestrator", f"submits warm-up (story {story})")
        finally:
            app.close()

    def test_it_is_the_next_turns_request_up_to_the_readers_line(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        # Head 1, tail 2: the scene closed at the sixth row is verbatim in
        # the seventh row's request and in eight rows alone, summarized
        # only once the reader's next line makes nine.
        root = tmp_path / "state"
        set_config(root, head_messages=1, min_tail_messages=2)
        set_config_provider(root, server, name="llamacpp")
        app = launch(root, server, spec="llamacpp/test-model")
        try:
            story = remembered(app)
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)  # the pass's own
            app.play("We continue.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 2)
            warmed = [body for body in server.requests if body.get("max_tokens") == 1][-1]
            app.play("Next line.")
            turn = scripted.chat_request(server, "Next line.")
            assert warmed["messages"] == turn["messages"][:-1]
        finally:
            app.close()

    def test_none_where_the_next_request_summarizes_what_this_one_did(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            app.play("I push the door.")
            app.play("I go down.")
            time.sleep(0.3)
            assert not said(app, "orchestrator", "submits warm-up")
            assert not [body for body in server.requests if body.get("max_tokens") == 1]
        finally:
            app.close()


class TestWarmUpAfterAPass:
    def test_none_before_any_turn_this_launch(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        for i in range(3):
            app.play(f"Turn number {i}.")
        app.close()
        app = launch(tmp_path / "state", server, spec="llamacpp/test-model")
        try:
            app.play("/extract")  # the story resumed, and a scene closed
            story = app.story_id
            wait_until(lambda: said(app, "orchestrator", f"after extractor (story {story})"))
            assert (
                f"after extractor (story {story}): nothing follows — "
                "the turns' window is unknown: no turn was played on it"
            ) in by(app, "orchestrator")
            assert not [body for body in server.requests if body.get("max_tokens") == 1]
        finally:
            app.close()

    def test_none_after_a_pass_that_asked_the_turns_model_and_closed_nothing(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            for i in range(3):
                app.play(f"Turn number {i}.")
            server.script = garbled_analysis
            app.play("/extract")  # the pass fails on what it cannot read
            story = app.story_id
            wait_until(lambda: said(app, "orchestrator", f"after extractor (story {story})"))
            assert (
                f"after extractor (story {story}): nothing follows — "
                "the pass closed no scene and asked the turns' model"
            ) in by(app, "orchestrator")
            assert not [body for body in server.requests if body.get("max_tokens") == 1]
        finally:
            app.close()


# ---------- helpers ----------


def local(server: scripted.ModelServer, tmp_path: Path) -> App:
    """The app on the scripted server as an engine on this machine — the
    one the warm-up warms."""
    root = tmp_path / "state"
    set_config_provider(root, server, name="llamacpp")
    return launch(root, server, spec="llamacpp/test-model")


def pass_in_flight(app: App) -> int:
    """Three turns played, then a forced pass over them still at the model,
    its answer slowed — the story's id once the pass has started. The
    caller sets the server's pace back once the call it makes has run."""
    for i in range(3):
        app.play(f"Turn number {i}.")
    story = app.story_id
    assert story is not None
    app.server.chunk_delay = 0.3
    app.api.stories.extraction.create(story)
    wait_until(lambda: any(is_analyst(body) for body in app.server.requests))
    return story


def is_analyst(body: dict[str, Any]) -> bool:
    """Whether a request is the pass's: the extraction prompt."""
    return "You are a story analyst" in str((body.get("messages") or [{}])[-1].get("content"))


def garbled_analysis(body: dict[str, Any]) -> str:
    """The extraction prompt answered with what no pass can read; every
    other prompt the default way."""
    return "garbled" if is_analyst(body) else scripted.default_script(body)


def card_answer(body: dict[str, Any]) -> str:
    """A request carrying a picture answered with a card; any other the
    default way."""
    content = (body.get("messages") or [{}])[-1].get("content")
    pictured = isinstance(content, list) and any(
        isinstance(part, dict) and part.get("type") == "image_url" for part in content
    )
    return json.dumps(CARD) if pictured else scripted.default_script(body)


def warm_ups_finished(app: App, story: int) -> list[str]:
    return [line for line in by(app, "warm-up") if line.startswith(f"finished (story {story})")]


def errors_filed(app: App) -> str:
    """The error log, every day of it, as one text."""
    logs = sorted((app.paths.root / "logs").glob("error-*.log"))
    return "".join(path.read_text(encoding="utf-8") for path in logs)


def supervised(app: App, *, question: str = "", rules: str = "Report the changes.") -> None:
    """The chat's story with the supervisor's templates the file's — its
    question opening with a word of prompts.toml's, so the load path is
    what the reviews are told apart by — its rules the file's too, the
    author's answers, tracker items and the names to choose from among
    them, and the server answering its reviews. The supervisor reads the
    whole story until the story says otherwise."""
    app.paths.prompts_file.write_text(
        'supervisor_full_prompt = """SUPERVISE\n{{current_state}}\n{{new_messages}}\n'
        '{{rules}}"""\n'
        'supervisor_rules_prompt = """{{#each clarifications}}'
        "Asked: {{question}} Answered: {{answer}}\n{{/each}}"
        "{{#each story_trackers}}Item: {{this}}\n{{/each}}"
        "{{#each cast}}Name: {{this}}\n{{/each}}"
        f'{{{{response_json}}}}\n{rules}"""\n',
        encoding="utf-8",
    )
    app.server.script = supervisor_script(question)


def supervisor_script(
    question: str = "", *, place: str = "the crypt"
) -> Callable[[dict[str, Any]], str]:
    """Every request answered the default way, but the supervisor's —
    held to its schema — with an update: the place named, Ilse on stage
    where the stage was empty, and the conversation and the picture as
    a review reports them."""

    def script(body: dict[str, Any]) -> str:
        if not is_supervisor_call(body):
            return scripted.default_script(body)
        return json.dumps(
            {
                "setting": {"place": place},
                "stage": {"characters": ["Ilse"]},
                "conversation": {"spoke": ["Ilse"], "addressed": [], "next": [], "intervene": []},
                "illustrator": {"draw": False, "aspect": "", "moment": "", "rating": "general"},
                "question": question,
            }
        )

    return script


def is_supervisor_call(body: dict[str, Any]) -> bool:
    messages = body.get("messages") or [{}]
    return scripted.content_text(messages[-1]).startswith("SUPERVISE")


def supervisor_calls(server: scripted.ModelServer) -> list[dict[str, Any]]:
    return [body for body in server.requests if is_supervisor_call(body)]


def ids(app: App) -> list[int]:
    return [message.id for message in app.messages]


def wait_for_state(
    app: App, message_id: int, *, until: Callable[[Any], bool] = lambda found: True
) -> Any:
    deadline = time.monotonic() + PATIENCE
    while True:
        found = app.store.states.get(message_id)
        if found is not None and until(found):
            return found
        assert time.monotonic() < deadline, "no state was stored"
        time.sleep(0.05)


def agents_log(app: App) -> list[str]:
    logs = sorted((app.paths.root / "logs").glob("agents-*.log"))
    return [line for path in logs for line in path.read_text(encoding="utf-8").splitlines()]


def parsed(app: App, source: str) -> list[tuple[str, str, str]]:
    """The log's lines under `source`: (time, level, message)."""
    found = []
    for line in agents_log(app):
        match = LINE.match(line)
        if match and match.group(2).strip() == source:
            found.append((match.group(1), match.group(3).strip(), match.group(4)))
    return found


def by(app: App, source: str) -> list[str]:
    return [message for _, _, message in parsed(app, source)]


def dropped(app: App, story: int | None, what: str, reason: str) -> bool:
    """Whether the orchestrator wrote that it dropped the story's jobs for
    `reason` — however many: a review may wait beside the pass."""
    line = re.compile(rf"drops \d+ {re.escape(what)} \(story {story}\): {re.escape(reason)}")
    return any(line.fullmatch(message) for message in by(app, "orchestrator"))


def said(app: App, source: str, start: str) -> bool:
    return any(message.startswith(start) for message in by(app, source))


def wait_until(condition: Callable[[], bool], timeout: float = PATIENCE) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "the agents never got there"
        time.sleep(0.05)
