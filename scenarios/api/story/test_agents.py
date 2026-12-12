"""The story's background agents, played against the real app: what the
orchestrator decides and writes down, the user's own calls coming first,
and the supervisor following a story after each reply.

The orchestrator submits every job with the reason it was asked for,
writes what follows a job's end — the warm-up after a pass that closed a
scene — and what it cancels or drops: a turn's start — a line or a
regenerate — cancels every warm-up not ended, an undo or a revert drops
the story's waiting jobs and stops its review running, a deletion stops
its running one too, so nothing is written for a story gone. What fails in submitting a turn's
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
the reader's line; after a pass, the warm-up isn't triggered by one
that asked the turns' model and closed nothing, nor by one before any
turn this launch.

The supervisor is on until the story says otherwise: a turn that ended
clean, a regenerate's too, has it review the story once its delay is
over — a reply cut midway is left to the next turn's review, the next
turn cancels a review not ended, its own covering both, and an undo
cancels one running, its state taken back with the reply — and the update
it answers, applied to the record, is stored as the state at the reply,
its empty values left out. On an engine of this machine it reads the
whole story (`full`): the turn's own request, cut where its new messages
begin, then the prompt's texts around them, each a turn — those the
request carried as it carried them, after a continue or a tool call,
and the reply it never sent. Elsewhere — an engine that cannot say where
it runs, a model served by another, the text wire, a model of the
story's own — it reads the last messages (`short`) in a request of its
own: the few before the state from a player's line, a card's row and a
tool's call and result left out, and those since; never on a model its
local engine is not running, nor loads one. Each way files its usage
under a purpose of its own. A review of the whole story that no longer
fits reads its last messages instead, and a question that does not fit
either way is skipped, not sent; a section switched off is not asked; a question to
the author is answered by asking again with the answer beside, three
times at most over the same messages; the author's answers and tracker
items and the names to choose from — a card's character and its player,
and a character the lore follows, among them — ride the rules. The
reader may force a review at a message — read as asked, else as the
story's reviews read it, over the story as it stands up to there — read
until done, or given up. The story's state
is read as it stands, or as it stood at a message, the faces of who is
on its stage beside it; the author's edits are a merge patch on it,
laid on the record wherever it is read — the play's request, the next
review, which bakes them in — kept by a review at the same message again
and by a fork. Each agent that defers has a timer of its own: the
review waits its delay whatever the user types, a forced one is due at
once, a pass waits for the user to go quiet, and a job put back after a
user call is released again by its timer.

The illustrator draws a message when the reader asks, where the story's
illustrator is on. Its prompt job reads the story as a review does — on
an engine of this machine the whole of it, the next turn's request as
it would be sent, then its prompt; elsewhere the last messages, from a
player's line, at its prompt's split mark, the premise beside them —
each way filing its usage under a purpose of its own, the engine holding
the model to a whole structured prompt. The picture it describes is
drawn by the story's engine at once, the story's addition after it, the
card portrait of each character in frame sent along and named, the
workflow's other reference branches pruned; it is kept as the message's
illustration, selected, with what the prompt job answered and what was
sent to draw it. Drawn again, the same is sent with a new seed — its
prompt as the reader edited it — and no model asked; stopped, ComfyUI is
told and nothing is kept; refused, nothing is kept and the drawing fails.
Its progress and a preview are followed on ComfyUI's WebSocket, its
history where there is none, and a drawing is written to the request log
as one request — the prompt queued — and its answer, the picture's type
and size.
"""

import json
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from otaku.agents.completion import AgentContextMode
from otaku.backend.api import CompletionType, InjectionPosition, Layout, ModelRef, ModelRole
from otaku.backend.app.paths import Paths
from otaku.backend.errors import Conflict, Invalid, NotFound
from otaku.backend.story.agents.orchestrator import AgentOrchestrator
from otaku.backend.story.state import services as story_state
from otaku.backend.story.state.services import get_open_question
from otaku.providers import DrawingAspect
from otaku.settings import models as models_file
from otaku.store.story import StorySettingDB
from scenarios.api.library.test_cards import CARD, CAT, SERAPHINA
from scenarios.api.story.test_lore import finished, remembered
from scenarios.support import server as scripted
from scenarios.support.drawing import (
    PREVIEW,
    STEPS,
    WORKFLOW,
    DrawingServer,
    inputs_of,
    texts_of,
)
from scenarios.support.harness import (
    MODEL,
    App,
    launch,
    set_config,
    set_config_provider,
    set_drawing_provider,
)

# How long a scenario waits on the agents' thread before calling it stuck.
PATIENCE = 10.0
# What the reader said, as a recording: a WAV's opening, which is all the
# scripted engine reads.
RECORDING = b"RIFF\x00\x00\x00\x00WAVEfmt "
# A reply calling the system info tool, which otaku runs.
TOOL_CALL = "Let me check.\n```otk-system-info\n```"
# A line of the agents log.
# What the illustrator's prompt jobs answer: a portrait of Mara.
STRUCTURED_PROMPT = {
    "caption": "The stairs",
    "prompt": "Mara on the stairs.",
    "characters": ["Mara"],
}
LINE = re.compile(
    r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) - (\S.{11}) - (INFO   |WARNING|ERROR  ) - (.*)$"
)


@pytest.mark.usefixtures("shallow_warm_ups")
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
            followed = f"after extractor (story {story}): submits warm-up (story {story}) — "
            assert any(
                line.startswith(followed) and "the next request differs" in line
                for line in orchestrator
            )
        finally:
            app.close()


@pytest.mark.usefixtures("shallow_warm_ups")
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
            fast_once_asked(server, "And on.")  # slow until the turn that cuts it begins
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

    @pytest.mark.skip(reason="races on slow runners: the warm-up can finish before the regenerate")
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


@pytest.mark.usefixtures("quick_reviews")
class TestSupervisor:
    def test_it_is_on_until_the_story_says_otherwise(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        story = app.ensure_story()
        app.api.stories.settings.update(story, "supervisor", enabled=False)
        app.play("I go down.")
        time.sleep(0.3)
        assert len(supervisor_calls(app.server)) == 1
        assert app.store.states.get(app.messages[-1].id) is None
        submitted = f"submits supervisor (story {story}, message {app.messages[-1].id})"
        assert not any(line.startswith(submitted) for line in by(app, "orchestrator"))

    def test_a_clean_turn_has_the_state_stored_at_its_reply(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        state = wait_for_state(app, app.messages[-1].id)
        assert state.record["setting"]["place"] == "The crypt"
        assert state.record["setting"]["days_passed"] == 0  # the story's start
        # who joined is in the scene: the characters section's keys
        assert state.record["characters"] == {"Ilse": {}}
        # the update as the model said it, its empty values left out
        assert state.update == {
            "setting": {"place": "The crypt", "days_rolled_over": 0},
            "stage": {"joined": ["Ilse"]},
            "conversation": {"spoke": "Ilse"},
        }
        assert (state.provider, state.model) == ("generic", "test-model")
        submitted = f"submits supervisor (story {app.story_id}"
        assert any(line.startswith(submitted) for line in by(app, "orchestrator"))

    def test_a_place_is_stored_opening_on_a_capital_the_update_as_the_model_wrote_it(
        self, app: App
    ) -> None:
        supervised(app)
        app.server.script = supervisor_script(place="the old mill")
        app.play("I push the door.")
        state = wait_for_state(app, app.messages[-1].id)
        assert state.record["setting"]["place"] == "The old mill"
        assert state.update["setting"]["place"] == "the old mill"

    def test_with_no_framing_of_its_own_the_play_is_told_nothing_of_the_state(
        self, app: App
    ) -> None:
        # the built-in framing is empty: nothing rides the request
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        app.play("I go down.")
        sent = scripted.chat_request(app.server, "I go down.")["messages"]
        assert [(m["role"], scripted.content_text(m)) for m in sent] == [
            ("user", "I push the door."),
            ("assistant", scripted.CHAT_REPLY),
            ("user", "I go down."),
        ]

    def test_while_a_review_runs_the_supervisor_says_so(self, app: App) -> None:
        # the line both frontends show of an agent at work
        supervised(app)
        app.server.chunk_delay = 0.3  # the supervisor's answer takes its time
        app.play("I push the door.")
        story = app.story_id
        wait_until(lambda: said(app, "supervisor", f"started (story {story}"))

        def at_work() -> bool:
            agent = app.api.app.status.get().agents["supervisor"]
            return agent.state.value == "running" and bool(agent.message)

        # its line is said as its run begins, a moment after the start is logged
        wait_until(at_work)
        app.server.chunk_delay = 0.0
        wait_for_state(app, app.messages[-1].id)
        assert app.api.app.status.get().agents["supervisor"].state.value != "running"

    def test_a_regenerate_has_its_take_reviewed(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        app.play("/regen")
        wait_for_state(app, app.messages[-1].id)
        assert len(supervisor_calls(app.server)) == 2

    def test_a_reply_cut_and_taken_again_has_one_review_of_the_take(self, app: App) -> None:
        supervised(app)
        app.server.fail_after = 1  # the reply's stream hangs up after its first piece
        app.play("I push the door.")
        app.server.fail_after = None
        app.play("/regen")
        wait_for_state(app, app.messages[-1].id)
        time.sleep(0.3)
        assert len(supervisor_calls(app.server)) == 1

    def test_on_this_machine_it_reads_the_whole_story_over_the_turns_request(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            supervised(app)
            app.play("I push the door.")
            wait_for_state(app, app.messages[-1].id)
            app.play("I go down.")
            second, story = app.messages[-1], app.story_id
            wait_for_state(app, second.id)
            turn = scripted.chat_request(server, "I go down.")["messages"]
            (_, call) = supervisor_calls(server)
            sent = call["messages"]
            # the turn's own request up to its newest line, then the prompt:
            # its text around the messages since the record, each a turn
            assert sent[: len(turn) - 1] == turn[:-1]
            line = scripted.content_text(sent[len(turn) - 1])
            assert line.startswith("SUPERVISE the whole story")
            # after the prompt's text a message opens a paragraph
            assert line.endswith("}\n\nI go down.")
            assert '"place": "The crypt"' in line  # the record it is asked against
            assert sent[len(turn)]["role"] == "assistant"
            assert scripted.content_text(sent[len(turn)]) == second.body  # never sent by the play
            assert scripted.content_text(sent[-1]).startswith("RULES")
            assert len(sent) == len(turn) + 2
            assert (call["temperature"], call["max_tokens"]) == (0, 2048)
            # held to the schema of what it is asked: no other key allowed
            schema = call["response_format"]["json_schema"]["schema"]
            assert "question" in schema["properties"] and schema["additionalProperties"] is False
            # someone is in the scene, the place given: only the time, never
            # given, is asked for until it is
            assert schema["properties"]["setting"]["required"] == ["time"]
            assert "stage" not in schema["required"]
            assert said(app, "supervisor", f"asking (story {story}, message {second.id}, full)")
            purposes = {row.purpose for row in app.api.usage.get(story_id=story).rows}
            assert "supervisor-full" in purposes and "supervisor-short" not in purposes
        finally:
            app.close()

    def test_the_state_rides_before_the_readers_line_and_a_review_carries_it(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            supervised(app, framing="Where we are: {{state.setting.place}}.")
            app.play("I push the door.")
            wait_for_state(app, app.messages[-1].id)
            app.play("I go down.")
            wait_for_state(app, app.messages[-1].id)
            turn = scripted.chat_request(server, "I go down.")["messages"]
            # at depth 1: before the reader's line, in the same message
            assert scripted.content_text(turn[-1]) == "Where we are: The crypt.\n\nI go down."
            # the review cuts the turn's request at that line: the framing,
            # before it, stays in what the review goes on from
            (_, call) = supervisor_calls(server)
            opening = next(
                scripted.content_text(m)
                for m in call["messages"]
                if "SUPERVISE" in scripted.content_text(m)
            )
            assert opening.startswith("Where we are: The crypt.\n\nSUPERVISE the whole story")
        finally:
            app.close()

    def test_messages_the_turns_request_summarized_are_read_in_its_story_so_far(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        # a state older than the request's verbatim tail: the messages since
        # it the request summarized reach the review as the request has
        # them — in its recap, before the prompt — and only those it carried
        # as its own turns ride as the review's new messages
        root = tmp_path / "state"
        set_config(root, head_messages=1, min_tail_messages=2)
        set_config_provider(root, server, name="llamacpp")
        app = launch(root, server, spec="llamacpp/test-model")
        try:
            supervised(app)
            story = app.ensure_story()
            app.api.stories.settings.update(story, "supervisor", enabled=False)
            remembered(app)  # rows 1-6, a scene closed over them
            app.play("We continue.")
            first_reply = app.messages[1].id
            app.store.states.set(story, first_reply, record={"setting": {"place": "The crypt"}})
            app.api.stories.settings.update(story, "supervisor", enabled=True)
            app.play("Next line.")
            wait_for_state(app, app.messages[-1].id)
            turn = scripted.chat_request(server, "Next line.")["messages"]
            assert not any("Turn number 1." in scripted.content_text(m) for m in turn)
            (call,) = supervisor_calls(server)
            texts = [scripted.content_text(m) for m in call["messages"]]
            opening = next(at for at, text in enumerate(texts) if "SUPERVISE" in text)
            # the turn's request up to the first message it carried since the state
            carried = next(
                at for at, m in enumerate(turn) if "We continue." in scripted.content_text(m)
            )
            assert call["messages"][:opening] == turn[:carried]
            assert "We continue." in texts[opening] and "Next line." in "\n".join(texts[opening:])
            assert not any("Turn number 1." in text or "Turn number 2." in text for text in texts)
        finally:
            app.close()

    def test_after_a_continue_it_goes_on_from_the_continues_request(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            supervised(app)
            story = app.ensure_story()
            app.api.stories.settings.update(story, "layout", values={"layout": Layout.CANVAS})
            app.play("She waited.")
            wait_for_state(app, app.messages[-1].id)
            list(app.api.stories.messages.create(story, line="", expected_head=app.head()))
            continued = app.messages[-1]
            assert [m.role for m in app.messages] == ["user", "assistant", "assistant"]
            wait_for_state(app, continued.id)
            played = [b for b in server.requests if "messages" in b and not is_supervisor_call(b)]
            sent_for_it = played[-1]["messages"]  # the continue's
            call = supervisor_calls(server)[-1]["messages"]
            # the story as the continue sent it, ending on the model's own row,
            # then the prompt, the continuation a turn of its own
            assert call[: len(sent_for_it)] == sent_for_it
            texts = [(m["role"], scripted.content_text(m)) for m in call[len(sent_for_it) :]]
            assert texts[0][0] == "user" and texts[0][1].startswith("SUPERVISE the whole story")
            assert texts[1] == ("assistant", continued.body.strip())
            assert texts[2][1].startswith("RULES")
        finally:
            app.close()

    def test_after_a_tool_call_the_rounds_ride_as_the_request_carried_them(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            supervised(app, otherwise=after_the_tool("It is late."))
            app.api.stories.settings.update(app.ensure_story(), "system_info", enabled=True)
            app.play("What time is it?")
            rows = app.messages
            assert [m.role for m in rows] == ["user", "assistant", "tool", "assistant"]
            wait_for_state(app, rows[-1].id)
            last_round = [body for body in server.requests if not is_supervisor_call(body)][-1]
            sent = last_round["messages"]  # the line, the call, the result framed
            (call,) = supervisor_calls(server)
            got = call["messages"]
            # the tool's prompt, as the play sent it before the line, then the prompt
            opening = scripted.content_text(got[0])
            assert opening.startswith(
                scripted.content_text(sent[0]).removesuffix("What time is it?")
            )
            assert "SUPERVISE the whole story" in opening and opening.endswith("What time is it?")
            assert got[1:3] == sent[1:3]
            assert (got[3]["role"], scripted.content_text(got[3])) == ("assistant", "It is late.")
        finally:
            app.close()

    def test_on_an_engine_that_cannot_say_where_it_runs_it_reads_the_last_messages(
        self, app: App
    ) -> None:
        supervised(app)
        app.play("I push the door.")
        first = app.messages[-1]
        wait_for_state(app, first.id)
        app.play("I go down.")
        second, story = app.messages[-1], app.story_id
        wait_for_state(app, second.id)
        opening, call = supervisor_calls(app.server)
        # at the story's start, nothing before the state
        assert "EARLIER" not in scripted.content_text(opening["messages"][0])
        # a request of its own: the few messages before the state, from a
        # player's line, and those since it, each a turn between the
        # prompt's texts
        texts = [(m["role"], scripted.content_text(m)) for m in call["messages"]]
        assert texts[0][0] == "user"
        assert texts[0][1].startswith("SUPERVISE the last messages\nEARLIER")
        assert texts[0][1].endswith("I push the door.")
        assert texts[1] == ("assistant", first.body)
        assert texts[2][1].startswith("STATE {") and texts[2][1].endswith("NEW\n\nI go down.")
        assert '"place": "The crypt"' in texts[2][1]
        assert texts[3] == ("assistant", second.body)
        assert texts[4][1].startswith("RULES") and len(texts) == 5
        assert said(app, "supervisor", f"asking (story {story}, message {second.id}, short)")
        purposes = {row.purpose for row in app.api.usage.get(story_id=story).rows}
        assert "supervisor-short" in purposes and "supervisor-full" not in purposes

    def test_the_last_messages_are_the_story_without_a_tools_call_or_its_result(
        self, app: App
    ) -> None:
        supervised(app, otherwise=after_the_tool("It is late."))
        app.api.stories.settings.update(app.ensure_story(), "system_info", enabled=True)
        app.play("What time is it?")
        wait_for_state(app, app.messages[-1].id)
        (call,) = supervisor_calls(app.server)
        sent = "\n".join(scripted.content_text(m) for m in call["messages"])
        assert "Let me check." in sent and "It is late." in sent
        assert "otk-system-info" not in sent and "Time: " not in sent

    def test_the_last_messages_leave_a_cards_row_out_and_open_at_a_players_line(
        self, app: App
    ) -> None:
        supervised(app, characters=["Seraphina"])
        card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
        story = app.ensure_story()
        app.api.stories.cards.create(
            story, card_id=card.id, name=card.name, persona="Alex", expected_head=None
        )
        greeting = app.messages[-1]
        app.play("I bow.")
        wait_for_state(app, app.messages[-1].id)
        app.play("I sit.")
        wait_for_state(app, app.messages[-1].id)
        first, second = (
            "\n".join(scripted.content_text(m) for m in call["messages"])
            for call in supervisor_calls(app.server)
        )
        # the card's character and its player are names to choose from
        assert "Name: Seraphina" in first and "Name: Alex" in first
        # the greeting before the first line is half an exchange: left out
        assert "/card" not in second and greeting.body not in second
        assert "EARLIER" in second and "I bow." in second

    def test_on_a_model_served_elsewhere_it_reads_the_last_messages(self, tmp_path: Path) -> None:
        server = scripted.ModelServer(models=("cloud",), managed=True)
        server.remote = {"cloud"}
        root = tmp_path / "state"
        set_config_provider(root, server, name="ollama")
        app = launch(root, server, spec="ollama/cloud")
        try:
            supervised(app)
            app.play("I push the door.")
            reply, story = app.messages[-1], app.story_id
            wait_for_state(app, reply.id)
            assert said(app, "supervisor", f"asking (story {story}, message {reply.id}, short)")
        finally:
            app.close()
            server.close()

    def test_on_the_text_wire_it_reads_the_last_messages(self, tmp_path: Path) -> None:
        # one text has no message to put the prompt in
        server = scripted.ModelServer()
        server.status = True
        root = tmp_path / "state"
        set_config_provider(root, server, name="omlx")
        paths = Paths.resolve(root)
        paths.ensure_tree()
        models_file.save(paths.models_file, MODEL, {models_file.TEMPLATE_KEY: "plain"})
        app = launch(root, server, spec=f"omlx/{MODEL}")
        try:
            supervised(app)
            story = app.ensure_story()
            app.api.stories.settings.update(story, "layout", values={"layout": Layout.NOVEL})
            assert app.api.stories.get(story).completion_type is CompletionType.TEXT
            app.play("I push the door.")
            reply = app.messages[-1]
            wait_for_state(app, reply.id)
            assert said(app, "supervisor", f"asking (story {story}, message {reply.id}, short)")
            (call,) = supervisor_calls(server)
            assert "messages" in call  # a chat request of its own, beside the story's text
        finally:
            app.close()
            server.close()

    def test_a_story_with_a_model_of_its_own_reads_its_last_messages_on_it(
        self, tmp_path: Path
    ) -> None:
        server = scripted.ModelServer(models=(MODEL, "judge"))
        app = launch(tmp_path / "state", server)
        try:
            app.play("/set think high")
            supervised(app)
            story = app.ensure_story()
            app.api.stories.settings.update(story, "supervisor", values={"model": "generic/judge"})
            app.play("I push the door.")
            reply = app.messages[-1]
            state = wait_for_state(app, reply.id)
            (call,) = supervisor_calls(server)
            assert call["model"] == "judge"
            # at that model's own thinking level, not the turns'
            assert scripted.chat_request(server, "I push the door.")["reasoning_effort"] == "high"
            assert "reasoning_effort" not in call and call["max_tokens"] == 2048
            assert said(app, "supervisor", f"asking (story {story}, message {reply.id}, short)")
            assert (state.provider, state.model) == ("generic", "judge")
        finally:
            app.close()
            server.close()

    def test_the_writing_model_named_as_its_own_is_stored_as_none_the_story_read_whole(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        # a model of its own reads the last messages; the writing model is
        # no model of its own, so the review goes on reading the whole story
        app = local(server, tmp_path)
        try:
            supervised(app)
            story = app.ensure_story()
            app.api.stories.settings.update(
                story, "supervisor", values={"model": f"llamacpp/{MODEL}"}
            )
            supervisor = next(
                each for each in app.api.stories.settings.list(story) if each.name == "supervisor"
            )
            assert next(v.value for v in supervisor.values if v.name == "model") == ""
            app.play("I push the door.")
            reply = app.messages[-1]
            wait_for_state(app, reply.id)
            assert said(app, "supervisor", f"asking (story {story}, message {reply.id}, full)")
        finally:
            app.close()

    def test_the_last_messages_open_on_the_storys_premise_never_whats_injected_beside_it(
        self, app: App
    ) -> None:
        supervised(app)
        story = app.ensure_story()
        app.api.stories.update(story, premise="Rain on the old town.")
        app.api.tools.prompt.update("questions", text="ASK ONE QUESTION")
        system = {"position": InjectionPosition()}
        app.api.stories.settings.update(story, "questions", enabled=True, values=system)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        turn = scripted.chat_request(app.server, "I push the door.")["messages"]
        assert "ASK ONE QUESTION" in scripted.content_text(turn[0])  # the play's system message
        (call,) = supervisor_calls(app.server)
        sent = "\n".join(scripted.content_text(m) for m in call["messages"])
        assert "PREMISE Rain on the old town." in sent
        assert "ASK ONE QUESTION" not in sent
        assert all(m["role"] != "system" for m in call["messages"])

    def test_a_story_with_no_premise_sends_none(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        (call,) = supervisor_calls(app.server)
        assert "PREMISE" not in scripted.content_text(call["messages"][0])

    def test_the_days_rolled_over_move_the_days_passed_and_the_date_on(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        first = app.messages[-1]
        story = app.story_id
        wait_for_state(app, first.id)
        edits = app.api.stories.messages.state.overrides
        # the author dates the scene, and counts a day already passed
        edits.update(story, first.id, patch={"setting": {"date": "1888-03-12", "days_passed": 1}})
        app.server.script = days_script(rolled=7)
        app.play("A week later.")
        state = wait_for_state(app, app.messages[-1].id)
        # counted from the record as the author's edits leave it
        assert state.record["setting"]["days_passed"] == 8
        assert state.record["setting"]["date"] == "1888-03-19"
        assert state.update["setting"]["days_rolled_over"] == 7

    def test_a_date_the_review_gives_stands_as_written(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        story = app.story_id
        wait_for_state(app, app.messages[-1].id)
        app.server.script = days_script(rolled=1, date="the 20th of March")
        app.play("Morning.")
        state = wait_for_state(app, app.messages[-1].id)
        assert state.record["setting"]["date"] == "the 20th of March"
        assert app.api.stories.state.get(story).record["setting"]["days_passed"] == 1

    def test_a_storys_own_model_whose_provider_is_gone_is_skipped_and_said(self, app: App) -> None:
        # a provider removed after the story picked one of its models: the
        # setting still names it, as the store keeps it
        supervised(app)
        story = app.ensure_story()
        held = {row.name: row for row in app.store.stories.get_settings(story)}
        values = {
            **(held["supervisor"].values if "supervisor" in held else {}),
            "model": "gone/judge",
        }
        app.store.stories.set_setting(story, StorySettingDB("supervisor", True, values))
        app.play("I push the door.")
        reply = app.messages[-1]
        wait_until(
            lambda: said(app, "supervisor", f"skipped (story {story}): gone/judge is not found")
        )
        wait_until(lambda: app.api.app.status.get().agents["supervisor"].state.value == "error")
        assert app.store.states.get(reply.id) is None
        assert not supervisor_calls(app.server)
        assert "Traceback" not in errors_filed(app)

    def test_a_review_never_loads_a_model_its_local_engine_is_not_running(
        self, tmp_path: Path
    ) -> None:
        # loading it would push the play's model out
        server = scripted.ModelServer(models=("alpha", "beta"), managed=True)
        root = tmp_path / "state"
        set_config_provider(root, server, name="ollama")
        app = launch(root, server, spec="ollama/alpha")
        try:
            supervised(app)
            story = app.ensure_story()
            app.api.stories.settings.update(story, "supervisor", values={"model": "ollama/beta"})
            app.play("I push the door.")
            wait_until(lambda: said(app, "supervisor", "finished"))
            assert supervisor_calls(server) == []
            assert "beta" not in server.loaded
            assert app.store.states.get(app.messages[-1].id) is None
            # "finished" is logged a moment before the runner marks the agent
            wait_until(lambda: app.api.app.status.get().agents["supervisor"].state.value == "error")
            skipped = [line for _, level, line in parsed(app, "supervisor") if level == "WARNING"]
            assert any(line.startswith(f"skipped (story {story})") for line in skipped)
        finally:
            app.close()
            server.close()

    def test_a_section_switched_off_is_not_asked(self, app: App) -> None:
        supervised(app)
        app.api.stories.settings.update(
            app.ensure_story(), "supervisor", values={"sections": {"conversation": False}}
        )
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        (call,) = supervisor_calls(app.server)
        rules = scripted.content_text(call["messages"][-1])
        assert '"setting"' in rules and '"conversation"' not in rules
        assert "Conversation followed." not in rules  # the rules read what is tracked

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

    def test_a_whole_story_no_longer_fitting_has_its_last_messages_read_instead(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        server.status = True  # omlx's status: the engine states the window loaded
        root = tmp_path / "state"
        set_config_provider(root, server, name="omlx")
        app = launch(root, server, spec="omlx/test-model")
        try:
            supervised(app)
            line = "I walk on through the long dark hall, counting the doors. " * 10
            for n in range(8):
                app.play(f"Turn {n}. {line}")
            wait_for_state(app, app.messages[-1].id)
            # the whole story, as the last review read it, no longer fits with
            # its answer; its last messages still do
            whole = sum(
                len(scripted.content_text(m)) // 4 for m in supervisor_calls(server)[-1]["messages"]
            )
            app.api.settings.update(context_limit=whole + 2048 - 20)
            app.play("I stop.")
            story = app.story_id
            wait_for_state(app, app.messages[-1].id)
            assert said(app, "supervisor", f"reading the last messages instead (story {story})")
            call = supervisor_calls(server)[-1]
            assert scripted.content_text(call["messages"][0]).startswith("SUPERVISE the last")
        finally:
            app.close()

    def test_the_last_messages_are_held_to_the_window_on_the_turns_model_alone(
        self, tmp_path: Path
    ) -> None:
        # on the text wire a review reads the last messages on the turns'
        # model; asked of a model of the story's own, the turns' window is
        # none of its business
        server = scripted.ModelServer(models=(MODEL, "judge"))
        server.status = True  # omlx's status: the engine states the window loaded
        server.loaded = {MODEL, "judge"}  # a review never loads one
        root = tmp_path / "state"
        set_config_provider(root, server, name="omlx")
        paths = Paths.resolve(root)
        paths.ensure_tree()
        models_file.save(paths.models_file, MODEL, {models_file.TEMPLATE_KEY: "plain"})
        app = launch(root, server, spec=f"omlx/{MODEL}")
        try:
            supervised(app, rules="Report every change to the scene. " * 40)
            story = app.ensure_story()
            app.api.stories.settings.update(story, "layout", values={"layout": Layout.NOVEL})
            app.api.settings.update(context_limit=1100)
            app.play("I push the door.")
            wait_until(lambda: said(app, "supervisor", "finished"))
            assert supervisor_calls(server) == []
            assert said(app, "supervisor", f"no room (story {story})")
            app.api.stories.settings.update(story, "supervisor", values={"model": "omlx/judge"})
            app.play("I go down.")
            wait_for_state(app, app.messages[-1].id)
            (call,) = supervisor_calls(server)
            assert call["model"] == "judge"
        finally:
            app.close()
            server.close()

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
        first, again = supervisor_calls(app.server)
        # the same input, the answer beside it
        assert again["messages"][:-1] == first["messages"][:-1]
        asked_again = scripted.content_text(again["messages"][-1])
        assert "Asked: Who holds the key? Answered: Ilse does." in asked_again
        state = wait_for_state(
            app, reply.id, until=lambda found: "clarifications" in (found.update or {})
        )
        assert state.update["clarifications"] == [
            {"question": "Who holds the key?", "answer": "Ilse does."}
        ]
        assert app.backend.run(lambda: get_open_question(app.backend, story)) == ""

    def test_the_authors_items_and_the_names_to_choose_from_ride_the_rules(self, app: App) -> None:
        supervised(app)
        items = {"world_trackers": "The brass key, the weather", "character_trackers": "Health"}
        app.api.stories.settings.update(app.ensure_story(), "supervisor", values=items)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        app.play("I go down.")
        wait_for_state(app, app.messages[-1].id)
        first, second = (
            scripted.content_text(call["messages"][-1]) for call in supervisor_calls(app.server)
        )
        # the author's items parted at the commas
        assert "Item: The brass key\nItem: the weather\n" in first
        assert "Character item: Health" in first
        # whoever the first review put on stage is a name the next chooses from
        assert "Name: Ilse" not in first and "Name: Ilse" in second
        # and is asked how each item stands for them
        assert '"Ilse":{"Health":""}' in second

    def test_a_character_the_lore_follows_is_a_name_to_choose_from(self, app: App) -> None:
        supervised(app)
        story = remembered(app)  # a scene closed, the Keeper followed through it
        finished(app, story)
        app.play("I go on.")
        wait_for_state(app, app.messages[-1].id)
        rules = scripted.content_text(supervisor_calls(app.server)[-1]["messages"][-1])
        assert "Name: Keeper" in rules

    def test_a_character_the_lore_follows_through_a_later_scene_is_no_name_yet(
        self, app: App
    ) -> None:
        # a review at a message before the scene closes knows the names the
        # story knew there
        supervised(app)
        story = remembered(app)
        finished(app, story)
        wait_for_state(app, app.messages[-1].id)
        scene_end = min(scene.end_message_id for scene in app.store.scenes.list(story))
        earlier = next(m for m in app.messages if m.role == "assistant" and m.id < scene_end)
        app.api.stories.review.create(story, message_id=earlier.id)
        wait_until(lambda: app.api.stories.review.get(story).status == "done")
        rules = scripted.content_text(supervisor_calls(app.server)[-1]["messages"][-1])
        assert "Name: Keeper" not in rules

    def test_an_item_the_author_stops_listing_leaves_the_states_made_after(self, app: App) -> None:
        supervised(app)
        story = app.ensure_story()
        items = {"world_trackers": "Days left, Weather"}
        app.api.stories.settings.update(story, "supervisor", values=items)
        app.play("I push the door.")
        first = app.messages[-1]
        wait_for_state(app, first.id)
        # as a review that tracked both would have left it
        tracked = {"Days left": "Three", "Weather": "Rain"}
        record = {**app.store.states.get(first.id).record, "world": tracked}
        app.store.states.set(story, first.id, record=record)
        app.api.stories.settings.update(story, "supervisor", values={"world_trackers": "Weather"})
        app.play("I go down.")
        second = wait_for_state(app, app.messages[-1].id)
        assert second.record["world"] == {"Weather": "Rain"}
        # the state made before keeps what was tracked then
        before = app.api.stories.messages.state.get(story, first.id)
        assert before.record["world"] == tracked

    def test_its_review_goes_out_at_the_turns_thinking_level(self, app: App) -> None:
        app.play("/set think high")
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        turn = scripted.chat_request(app.server, "I push the door.")
        (call,) = supervisor_calls(app.server)
        # the level's knobs, sent alike: the chat template renders them
        knobs = ("reasoning_effort", "chat_template_kwargs")
        assert turn["reasoning_effort"] == "high"
        assert {key: call.get(key) for key in knobs} == {key: turn.get(key) for key in knobs}
        # a review that thinks has room to, beside its answer
        assert call["max_tokens"] == 2048 + 2048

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

    def test_the_next_turn_cancels_a_review_and_its_own_covers_both(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        app.server.chunk_delay = 0.2  # the supervisor's answer takes its time
        app.play("I go down.")
        second, story = app.messages[-1], app.story_id
        wait_until(lambda: said(app, "supervisor", f"started (story {story}, message {second.id})"))
        fast_once_asked(app.server, "I wait.")  # slow until the turn that cuts it begins
        app.play("I wait.")
        third = app.messages[-1]
        wait_for_state(app, third.id)
        assert app.store.states.get(second.id) is None
        cancelled = f"cancels supervisor (story {story}, message {second.id}): a turn began"
        assert cancelled in by(app, "orchestrator")
        covering = "\n".join(
            scripted.content_text(m) for m in supervisor_calls(app.server)[-1]["messages"]
        )
        assert "I go down." in covering and "I wait." in covering

    def test_an_undo_cancels_a_review_running_and_nothing_is_stored(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        wait_for_state(app, app.messages[-1].id)
        app.server.chunk_delay = 0.2  # the supervisor's answer takes its time
        app.play("I go down.")
        second, story = app.messages[-1], app.story_id
        label = f"story {story}, message {second.id}"
        wait_until(lambda: said(app, "supervisor", f"started ({label})"))
        app.play("/undo")
        app.server.chunk_delay = 0.0
        wait_until(lambda: said(app, "supervisor", f"finished ({label}): cancelled"))
        assert f"cancels supervisor ({label}): an undo" in by(app, "orchestrator")
        assert app.store.states.get(second.id) is None


@pytest.mark.usefixtures("quick_reviews")
class TestTheReadersReview:
    def test_one_at_the_newest_reply_reads_the_whole_story_as_its_turns_review_did(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            supervised(app)
            app.play("I push the door.")
            wait_for_state(app, app.messages[-1].id)
            app.play("I go down.")
            newest, story = app.messages[-1], app.story_id
            wait_for_state(app, newest.id)
            server.script = supervisor_script(place="The stair")
            started = app.api.stories.review.create(story, message_id=newest.id)
            assert started.value.status == "running" and started.notice
            state = wait_for_state(
                app, newest.id, until=lambda found: found.record["setting"]["place"] == "The stair"
            )
            assert state.record["characters"] == {"Ilse": {}}
            wait_until(lambda: app.api.stories.review.get(story).status == "done")
            assert app.api.stories.review.get(story).report
            asked = (
                f"submits supervisor (story {story}, message {newest.id}): "
                "the reader asked for it, reading full"
            )
            assert asked in by(app, "orchestrator")
            # the play's request for the message, as the story stands: the
            # one the turn sent, and the same messages since the same state
            automatic, forced = supervisor_calls(server)[1:]
            assert forced["messages"] == automatic["messages"]
        finally:
            app.close()

    def test_one_at_an_earlier_reply_goes_over_the_story_up_to_it(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            supervised(app)
            app.play("I push the door.")
            first = app.messages[-1]
            wait_for_state(app, first.id)
            app.play("I go down.")
            wait_for_state(app, app.messages[-1].id)
            story = app.story_id
            app.api.stories.review.create(story, message_id=first.id)
            wait_until(lambda: app.api.stories.review.get(story).status == "done")
            forced = supervisor_calls(server)[-1]
            sent = " ".join(scripted.content_text(message) for message in forced["messages"])
            assert "I push the door." in sent and "I go down." not in sent
        finally:
            app.close()

    def test_it_reads_the_story_the_way_it_is_asked_to(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            supervised(app)
            app.play("I push the door.")
            reply, story = app.messages[-1], app.story_id
            wait_for_state(app, reply.id)
            app.api.stories.review.create(story, message_id=reply.id, mode=AgentContextMode.SHORT)
            wait_until(lambda: app.api.stories.review.get(story).status == "done")
            asked = (
                f"submits supervisor (story {story}, message {reply.id}): "
                "the reader asked for it, reading short"
            )
            assert asked in by(app, "orchestrator")
            forced = supervisor_calls(server)[-1]
            opening = scripted.content_text(forced["messages"][0])
            assert opening.startswith("SUPERVISE the last messages")
        finally:
            app.close()

    def test_one_on_a_model_its_engine_is_not_running_ends_failed_with_its_report(
        self, tmp_path: Path
    ) -> None:
        server = scripted.ModelServer(models=("alpha", "beta"), managed=True)
        root = tmp_path / "state"
        set_config_provider(root, server, name="ollama")
        app = launch(root, server, spec="ollama/alpha")
        try:
            supervised(app)
            story = app.ensure_story()
            app.play("I push the door.")
            reply = app.messages[-1]
            wait_for_state(app, reply.id)
            app.api.stories.settings.update(story, "supervisor", values={"model": "ollama/beta"})
            app.api.stories.review.create(story, message_id=reply.id)
            wait_until(lambda: said(app, "supervisor", f"skipped (story {story})"))
            wait_until(lambda: app.api.stories.review.get(story).status != "running")
            review = app.api.stories.review.get(story)
            assert review.status == "failed" and review.report
            assert "beta" not in server.loaded
        finally:
            app.close()
            server.close()

    def test_one_at_a_cards_row_finds_nothing_played_and_stores_nothing(self, app: App) -> None:
        supervised(app)
        card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
        story = app.ensure_story()
        app.api.stories.cards.create(
            story, card_id=card.id, name=card.name, persona="Alex", expected_head=None
        )
        card_row = app.messages[0]
        assert card_row.kind == "card"
        app.api.stories.review.create(story, message_id=card_row.id)
        wait_until(lambda: app.api.stories.review.get(story).status != "running")
        review = app.api.stories.review.get(story)
        assert review.status == "done" and review.report
        assert supervisor_calls(app.server) == []
        assert app.store.states.get(card_row.id) is None

    def test_one_reading_the_whole_story_asks_the_turns_model_whatever_the_storys_own(
        self, tmp_path: Path
    ) -> None:
        server = scripted.ModelServer(models=(MODEL, "judge"))
        server.status = True
        server.loaded = {MODEL, "judge"}
        root = tmp_path / "state"
        set_config_provider(root, server, name="omlx")
        app = launch(root, server, spec=f"omlx/{MODEL}")
        try:
            supervised(app)
            app.play("I push the door.")
            reply, story = app.messages[-1], app.story_id
            wait_for_state(app, reply.id)
            app.api.stories.settings.update(story, "supervisor", values={"model": "omlx/judge"})
            app.api.stories.review.create(story, message_id=reply.id, mode=AgentContextMode.FULL)
            wait_until(lambda: app.api.stories.review.get(story).status == "done")
            assert supervisor_calls(server)[-1]["model"] == MODEL
        finally:
            app.close()
            server.close()

    def test_with_no_turn_this_launch_it_is_cut_to_the_models_window_as_listed(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        # no turn has told the window yet: the model's own, as last listed —
        # never loaded to learn it — rather than the default
        app = local(server, tmp_path)
        supervised(app)
        app.play("I push the door.")
        reply, story = app.messages[-1], app.story_id
        wait_for_state(app, reply.id)
        app.close()
        server.window = 300  # too small for the story's request
        app = launch(tmp_path / "state", server, spec=f"llamacpp/{MODEL}")
        try:
            supervised(app)
            with pytest.raises(Conflict):
                app.api.stories.review.create(
                    story, message_id=reply.id, mode=AgentContextMode.FULL
                )
        finally:
            app.close()
        server.window = None  # the listing's own window, roomy
        app = launch(tmp_path / "state", server, spec=f"llamacpp/{MODEL}")
        try:
            supervised(app)
            started = app.api.stories.review.create(
                story, message_id=reply.id, mode=AgentContextMode.FULL
            )
            assert started.value.status == "running"
            wait_until(lambda: app.api.stories.review.get(story).status == "done")
        finally:
            app.close()

    def test_one_reading_the_whole_story_at_its_first_line_goes_over_that_line(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        # the story's first message had no request of the play's before it
        app = local(server, tmp_path)
        try:
            supervised(app)
            app.play("I push the door.")
            line, reply = app.messages
            story = app.story_id
            wait_for_state(app, reply.id)
            app.api.stories.review.create(story, message_id=line.id)
            state = wait_for_state(app, line.id)
            assert state.record["characters"] == {"Ilse": {}}
            sent = "\n".join(
                scripted.content_text(m) for m in supervisor_calls(server)[-1]["messages"]
            )
            assert "I push the door." in sent and scripted.CHAT_REPLY not in sent
        finally:
            app.close()

    def test_one_reading_the_whole_story_where_it_does_not_fit_is_refused(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            supervised(app)
            story = app.ensure_story()
            app.api.stories.settings.update(story, "supervisor", enabled=False)
            for turn in range(4):
                app.play(f"Turn number {turn}. " + "x" * 8000)
            app.api.stories.settings.update(story, "supervisor", enabled=True)
            app.api.settings.update(context_limit=600)
            reply = app.messages[-1]
            with pytest.raises(Conflict):
                app.api.stories.review.create(
                    story, message_id=reply.id, mode=AgentContextMode.FULL
                )
            assert supervisor_calls(server) == []
            # its last messages are a request of their own, which may yet fit
            started = app.api.stories.review.create(
                story, message_id=reply.id, mode=AgentContextMode.SHORT
            )
            assert started.value.status == "running"
        finally:
            app.close()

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
        with pytest.raises(NotFound):
            app.api.stories.review.create(10_000, message_id=reply.id)
        app.api.stories.settings.update(story, "supervisor", enabled=False)
        with pytest.raises(Conflict):
            app.api.stories.review.create(story, message_id=reply.id)

    def test_it_is_given_up_and_stores_nothing(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        reply, story = app.messages[-1], app.story_id
        wait_for_state(app, reply.id)
        app.server.script = supervisor_script(place="The stair")
        app.server.chunk_delay = 0.3  # the supervisor's answer takes its time
        app.api.stories.review.create(story, message_id=reply.id)
        wait_until(lambda: len(supervisor_calls(app.server)) == 2)
        app.api.stories.review.delete(story)
        app.server.chunk_delay = 0.0
        wait_until(lambda: app.api.stories.review.get(story).status == "cancelled")
        state = app.store.states.get(reply.id)
        assert state is not None and state.record["setting"]["place"] == "The crypt"
        with pytest.raises(Conflict):
            app.api.stories.review.delete(story)  # none waits or runs

    def test_a_story_with_no_review_this_launch_has_none(self, app: App) -> None:
        with pytest.raises(NotFound):
            app.api.stories.review.get(app.ensure_story())


@pytest.mark.usefixtures("quick_reviews")
class TestTheStoryState:
    def test_none_until_the_supervisor_made_one(self, app: App) -> None:
        story = app.ensure_story()
        app.api.stories.settings.update(story, "supervisor", enabled=False)
        app.play("I push the door.")
        with pytest.raises(NotFound):
            app.api.stories.state.get(story)
        with pytest.raises(NotFound):
            app.api.stories.messages.state.get(story, app.messages[-1].id)

    def test_as_it_stands_or_as_it_stood_at_a_message(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        first = app.messages[-1]
        wait_for_state(app, first.id)
        app.server.script = supervisor_script(place="The stair")
        app.play("I go down.")
        line, second = app.messages[-2:]
        story = app.story_id
        wait_for_state(app, second.id)
        newest = app.api.stories.state.get(story)
        assert (newest.message_id, newest.record["setting"]["place"]) == (second.id, "The stair")
        at = app.api.stories.messages.state.get(story, first.id)
        assert (at.message_id, at.record["setting"]["place"]) == (first.id, "The crypt")
        # at a message with none of its own, the newest before it — where it was made
        before = app.api.stories.messages.state.get(story, line.id)
        assert before.message_id == first.id
        assert (before.update, before.overrides) == (at.update, {})
        assert before.updated_at.tzinfo is not None

    def test_a_story_not_there_a_message_not_its_or_one_before_any_state_finds_none(
        self, app: App
    ) -> None:
        supervised(app)
        app.play("I push the door.")
        line, reply = app.messages
        story = app.story_id
        wait_for_state(app, reply.id)
        with pytest.raises(NotFound):
            app.api.stories.state.get(10_000)
        with pytest.raises(NotFound):
            app.api.stories.messages.state.get(story, 10_000)
        with pytest.raises(NotFound):
            app.api.stories.messages.state.get(story, line.id)

    def test_who_is_on_its_stage_comes_with_their_cards_portrait(self, app: App) -> None:
        # matched by name, whatever the case; none for one with no card
        supervised(app, characters=["seraphina", "Ilse"])
        card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
        story = app.ensure_story()
        app.api.stories.cards.create(
            story, card_id=card.id, name=card.name, persona="Alex", expected_head=None
        )
        app.play("I bow.")
        wait_for_state(app, app.messages[-1].id)
        portraits = app.api.stories.state.get(story).portraits
        assert set(portraits) == {"seraphina", "Ilse"}
        assert portraits["Ilse"] is None
        main = app.api.cards.get(card.id).pictures[0]
        assert portraits["seraphina"] is not None and portraits["seraphina"].file == main.file

    def test_a_character_named_by_an_alias_comes_with_their_cards_portrait(self, app: App) -> None:
        # brought in under another name, the card's own is the character's alias
        supervised(app, characters=["seraphina"])
        card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
        story = app.ensure_story()
        app.api.stories.cards.create(
            story, card_id=card.id, name="Sera", persona="Alex", expected_head=None
        )
        app.play("I bow.")
        wait_for_state(app, app.messages[-1].id)
        portraits = app.api.stories.state.get(story).portraits
        main = app.api.cards.get(card.id).pictures[0]
        assert portraits["seraphina"] is not None and portraits["seraphina"].file == main.file


@pytest.mark.usefixtures("quick_reviews")
class TestTheStateEdits:
    def test_an_edit_is_laid_on_the_record_the_review_made_which_stays_as_it_was(
        self, app: App
    ) -> None:
        supervised(app)
        app.play("I push the door.")
        reply, story = app.messages[-1], app.story_id
        wait_for_state(app, reply.id)
        head = app.head(story)
        patch = {"setting": {"place": "The stair"}}
        changed = app.api.stories.messages.state.overrides.update(story, reply.id, patch=patch)
        assert changed.notice
        assert changed.value.record["setting"]["place"] == "The stair"
        assert changed.value.record["characters"] == {"Ilse": {}}
        assert changed.value.overrides == patch
        assert app.api.stories.state.get(story).record["setting"]["place"] == "The stair"
        stored = app.store.states.get(reply.id)
        assert stored is not None and stored.record["setting"]["place"] == "The crypt"
        assert stored.overrides == patch
        assert app.head(story) == head  # an edit moves no head

    def test_a_patch_merges_into_the_edits_null_taking_one_back_a_delete_every_one(
        self, app: App
    ) -> None:
        supervised(app)
        app.play("I push the door.")
        reply, story = app.messages[-1], app.story_id
        wait_for_state(app, reply.id)
        edits = app.api.stories.messages.state.overrides
        edits.update(story, reply.id, patch={"setting": {"place": "The stair"}})
        both = edits.update(story, reply.id, patch={"setting": {"time": "dawn"}}).value
        assert both.overrides == {"setting": {"place": "The stair", "time": "dawn"}}
        one = edits.update(story, reply.id, patch={"setting": {"place": None}}).value
        assert one.overrides == {"setting": {"time": "dawn"}}
        assert one.record["setting"]["place"] == "The crypt"
        # a list is set whole
        moved = edits.update(story, reply.id, patch={"stage": {"joined": ["Ilse", "Mara"]}})
        assert moved.value.record["stage"]["joined"] == ["Ilse", "Mara"]
        cleared = edits.delete(story, reply.id)
        assert cleared.notice and cleared.value.overrides == {}
        assert cleared.value.record == app.store.states.get(reply.id).record
        assert app.store.states.get(reply.id).overrides == {}

    def test_an_edit_at_a_message_lands_on_the_state_its_read_answers(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        first, story = app.messages[-1], app.story_id
        wait_for_state(app, first.id)
        app.api.stories.settings.update(story, "supervisor", enabled=False)
        app.play("I go down.")
        line = app.messages[-2]
        patch = {"setting": {"place": "The stair"}}
        changed = app.api.stories.messages.state.overrides.update(story, line.id, patch=patch)
        assert changed.value.message_id == first.id
        assert app.store.states.get(first.id).overrides == patch
        assert app.store.states.get(line.id) is None

    def test_an_edit_that_is_no_object_or_with_no_state_to_edit_is_refused(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        line, reply = app.messages
        story = app.story_id
        wait_for_state(app, reply.id)
        edits = app.api.stories.messages.state.overrides
        with pytest.raises(Invalid):
            edits.update(story, reply.id, patch=["The stair"])  # type: ignore[arg-type]
        with pytest.raises(NotFound):
            edits.update(story, line.id, patch={"setting": {"place": "The stair"}})
        with pytest.raises(NotFound):
            edits.update(story, 10_000, patch={"setting": {"place": "The stair"}})
        with pytest.raises(NotFound):
            edits.delete(story, line.id)
        assert app.store.states.get(reply.id).overrides == {}

    def test_an_edited_place_is_stored_opening_on_a_capital(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        reply = app.messages[-1]
        wait_for_state(app, reply.id)
        patch = {"setting": {"place": "the stair"}}
        changed = app.api.stories.messages.state.overrides.update(
            app.story_id, reply.id, patch=patch
        )
        assert changed.value.overrides == {"setting": {"place": "The stair"}}
        assert changed.value.record["setting"]["place"] == "The stair"

    def test_the_next_request_carries_the_state_as_edited(self, app: App) -> None:
        supervised(app, framing="Where we are: {{state.setting.place}}.")
        app.play("I push the door.")
        reply, story = app.messages[-1], app.story_id
        wait_for_state(app, reply.id)
        app.server.script = supervisor_script(place="")
        app.play("I look around.")
        told = "\n".join(
            scripted.content_text(m)
            for m in scripted.chat_request(app.server, "I look around.")["messages"]
        )
        assert "Where we are: The crypt." in told
        # the reply the next line answers, its place unchanged, edited
        answered = wait_for_state(app, app.messages[-1].id)
        patch = {"setting": {"place": "The stair"}}
        app.api.stories.messages.state.overrides.update(story, answered.message_id, patch=patch)
        app.play("I go down.")
        told = "\n".join(
            scripted.content_text(m)
            for m in scripted.chat_request(app.server, "I go down.")["messages"]
        )
        assert "Where we are: The stair." in told and "The crypt" not in told

    def test_the_review_after_an_edit_starts_from_it_and_bakes_it_into_its_record(
        self, app: App
    ) -> None:
        supervised(app)
        app.play("I push the door.")
        first, story = app.messages[-1], app.story_id
        wait_for_state(app, first.id)
        patch = {"setting": {"place": "The stair"}}
        app.api.stories.messages.state.overrides.update(story, first.id, patch=patch)
        app.server.script = supervisor_script(place="")  # the place did not change
        app.play("I go down.")
        second = wait_for_state(app, app.messages[-1].id)
        asked = "\n".join(
            scripted.content_text(m) for m in supervisor_calls(app.server)[-1]["messages"]
        )
        assert '"place": "The stair"' in asked and "The crypt" not in asked
        assert second.record["setting"]["place"] == "The stair"
        assert second.overrides == {}
        # the state edited is never made again
        assert app.store.states.get(first.id).record["setting"]["place"] == "The crypt"

    def test_a_review_at_the_same_message_again_keeps_the_edits(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        reply, story = app.messages[-1], app.story_id
        wait_for_state(app, reply.id)
        patch = {"setting": {"time": "dawn"}}
        app.api.stories.messages.state.overrides.update(story, reply.id, patch=patch)
        app.server.script = supervisor_script(place="The vault")
        app.api.stories.review.create(story, message_id=reply.id)
        stored = wait_for_state(
            app, reply.id, until=lambda found: found.record["setting"]["place"] == "The vault"
        )
        assert stored.overrides == patch
        read = app.api.stories.state.get(story).record["setting"]
        assert (read["place"], read["time"]) == ("The vault", "dawn")

    def test_a_fork_takes_the_edits_with_its_states(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        reply, story = app.messages[-1], app.story_id
        wait_for_state(app, reply.id)
        patch = {"setting": {"place": "The stair"}}
        app.api.stories.messages.state.overrides.update(story, reply.id, patch=patch)
        app.play("/fork")
        fork = app.story_id
        assert fork != story
        assert app.api.stories.state.get(fork).overrides == patch
        assert app.api.stories.state.get(fork).record["setting"]["place"] == "The stair"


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
                f"after extractor (story {story}): warm-up isn't triggered — "
                "the story's warm-up is off"
            ) in by(app, "orchestrator")
            assert not [body for body in server.requests if body.get("max_tokens") == 1]
        finally:
            app.close()


class TestAgentTimers:
    """Each agent that defers has a timer releasing its own jobs alone:
    the extractor's once the user has been quiet for the idle time, the
    supervisor's once a review's delay is over, a job put back after a
    user call deferred again and its timer started over."""

    def test_a_turns_review_waits_its_delay_whatever_the_user_types(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        ended = time.monotonic()
        while time.monotonic() - ended < 2.5:  # typing all the while
            app.backend.note_typing()
            assert supervisor_calls(app.server) == []
            time.sleep(0.25)
        wait_until(lambda: len(supervisor_calls(app.server)) == 1)
        # the delay counted from the turn alone: typing never put it off
        assert time.monotonic() - ended < 4.5
        assert "releases 1 supervisor job(s): the delay is over" in by(app, "orchestrator")
        wait_for_state(app, app.messages[-1].id)

    def test_a_review_still_waiting_its_delay_is_cancelled_by_the_next_turn(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        first, story = app.messages[-1], app.story_id
        app.play("I go down.")  # well within the first review's delay
        second = app.messages[-1]
        cancelled = f"cancels supervisor (story {story}, message {first.id}): a turn began"
        assert cancelled in by(app, "orchestrator")
        wait_for_state(app, second.id)
        assert app.store.states.get(first.id) is None
        assert len(supervisor_calls(app.server)) == 1

    def test_a_take_regenerated_within_the_delay_has_the_one_review(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        first, story = app.messages[-1], app.story_id
        app.play("/regen")  # well within the first review's delay
        take = app.messages[-1]
        cancelled = f"cancels supervisor (story {story}, message {first.id}): a turn began"
        assert cancelled in by(app, "orchestrator")
        wait_for_state(app, take.id)
        assert app.store.states.get(first.id) is None
        assert len(supervisor_calls(app.server)) == 1

    def test_one_timer_holds_every_storys_review_started_over_by_each(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        time.sleep(1.5)
        app.play("/new")
        app.play("Elsewhere, I wait.")
        # past the first review's own delay, inside the second's
        time.sleep(2.0)
        assert supervisor_calls(app.server) == []
        wait_until(lambda: len(supervisor_calls(app.server)) == 2)
        assert "releases 2 supervisor job(s): the delay is over" in by(app, "orchestrator")

    def test_a_forced_review_is_due_at_once(self, app: App) -> None:
        supervised(app)
        app.play("I push the door.")
        reply, story = app.messages[-1], app.story_id
        wait_for_state(app, reply.id)
        asked = time.monotonic()
        app.api.stories.review.create(story, message_id=reply.id)
        wait_until(lambda: len(supervisor_calls(app.server)) == 2)
        assert time.monotonic() - asked < 2.0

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
            assert "releases 1 extractor job(s): the user is idle" in by(app, "orchestrator")
        finally:
            app.close()

    def test_each_timer_releases_its_own_agents_jobs_alone(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, idle_seconds=3600)  # the turn's pass waits for quiet
        app = launch(root, server)
        try:
            supervised(app)
            app.play("I push the door.")
            story = app.story_id
            wait_for_state(app, app.messages[-1].id)
            assert said(app, "extractor", f"submitted (story {story}): deferred")
            assert not said(app, "extractor", f"released (story {story})")
            assert not any("extractor job(s)" in line for line in by(app, "orchestrator"))
        finally:
            app.close()

    @pytest.mark.usefixtures("quick_reviews")
    def test_a_review_put_back_after_a_user_call_is_released_again_by_its_timer(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)  # a call on this machine gives way
        try:
            supervised(app)
            server.chunk_delay = 0.2  # the supervisor's answer takes its time
            app.play("I push the door.")
            reply, story = app.messages[-1], app.story_id
            started = f"started (story {story}, message {reply.id})"
            wait_until(lambda: said(app, "supervisor", started))
            # a turn of another story on the same engine: a user call, which
            # no review of its own follows
            app.play("/new")
            other = app.ensure_story()
            app.api.stories.settings.update(other, "supervisor", enabled=False)
            app.play("Elsewhere, I wait.")
            server.chunk_delay = 0.0
            assert said(app, "supervisor", f"put back (story {story}, message {reply.id})")
            wait_for_state(app, reply.id)
            released = "releases 1 supervisor job(s): the delay is over"
            assert by(app, "orchestrator").count(released) == 2
        finally:
            app.close()


@pytest.mark.usefixtures("shallow_warm_ups", "quick_reviews")
class TestWarmUpAtATurnsEnd:
    def test_a_turn_whose_next_request_summarizes_another_scene_warms_it(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, head_messages=1, min_tail_messages=2)
        set_config_provider(root, server, name="llamacpp")
        app = launch(root, server, spec="llamacpp/test-model")
        try:
            story = remembered_settled(app)  # a scene closed right up to the last message
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)  # the pass's own
            app.play("We continue.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 2)
            # decided as the review that follows the turn ended
            assert any(
                line.startswith(f"after supervisor (story {story}")
                and f"submits warm-up (story {story}) — the next request differs" in line
                for line in by(app, "orchestrator")
            )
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
            story = remembered_settled(app)
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)  # the pass's own
            app.play("We continue.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 2)
            warmed = [body for body in server.requests if body.get("max_tokens") == 1][-1]
            app.play("Next line.")
            turn = scripted.chat_request(server, "Next line.")
            assert warmed["messages"] == turn["messages"][:-1]
        finally:
            app.close()

    def test_it_waits_for_the_review_that_follows_the_turn(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        # the review reads the turn's request again on the same engine: a
        # warm-up before it would be undone by it
        root = tmp_path / "state"
        set_config(root, head_messages=1, min_tail_messages=2)
        set_config_provider(root, server, name="llamacpp")
        app = launch(root, server, spec="llamacpp/test-model")
        try:
            supervised(app)
            story = remembered_settled(app)
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
            app.play("We continue.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 2)
            asked = [at for at, body in enumerate(server.requests) if is_supervisor_call(body)]
            warmed = [at for at, body in enumerate(server.requests) if body.get("max_tokens") == 1]
            assert asked and asked[-1] < warmed[-1]
        finally:
            app.close()

    def test_with_no_review_following_it_is_decided_at_the_turns_end(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config(root, head_messages=1, min_tail_messages=2)
        set_config_provider(root, server, name="llamacpp")
        app = launch(root, server, spec="llamacpp/test-model")
        try:
            story = remembered_settled(app)
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)  # the pass's own
            app.api.stories.settings.update(story, "supervisor", enabled=False)
            reviews = len(supervisor_calls(server))
            app.play("We continue.")
            reply = app.messages[-1]
            wait_until(lambda: len(warm_ups_finished(app, story)) == 2)
            # no review of the turn, nothing decided after one
            assert len(supervisor_calls(server)) == reviews
            assert not said(
                app, "orchestrator", f"after supervisor (story {story}, message {reply.id})"
            )
        finally:
            app.close()

    def test_none_where_the_next_request_differs_only_by_the_reply(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app = local(server, tmp_path)
        try:
            app.play("I push the door.")
            app.play("I go down.")
            wait_until(lambda: len(by(app, "orchestrator")) >= 6)
            time.sleep(0.3)
            assert not said(app, "orchestrator", "submits warm-up")
            assert not [body for body in server.requests if body.get("max_tokens") == 1]
        finally:
            app.close()


@pytest.mark.usefixtures("shallow_warm_ups")
class TestWarmUpOnAMemoryChange:
    """A scene's summary, a pinned message the recap quotes, the shared
    reminder: each a write the next request reads further back than the
    newest turn, which warms the story the engine holds."""

    def test_a_scene_edited_warms_the_story(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app, story = summarized(server, tmp_path)
        try:
            warmed = len(warm_ups_finished(app, story))
            (scene, *_) = app.api.stories.scenes.list(story)
            app.api.stories.scenes.update(story, scene.id, summary="The gate stood open all night.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == warmed + 1)
            assert said(app, "orchestrator", f"submits warm-up (story {story}): a scene was edited")
        finally:
            app.close()

    def test_a_message_the_recap_quotes_pinned_warms_the_story(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app, story = summarized(server, tmp_path)
        try:
            warmed = len(warm_ups_finished(app, story))
            summarized_reply = app.messages[1]
            app.api.stories.messages.update(story, summarized_reply.id, pinned=True)
            wait_until(lambda: len(warm_ups_finished(app, story)) == warmed + 1)
            assert said(
                app, "orchestrator", f"submits warm-up (story {story}): a message's pin changed"
            )
        finally:
            app.close()

    def test_the_shared_reminder_rewritten_warms_the_story(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app, story = summarized(server, tmp_path)
        try:
            app.api.shared_reminder.update(text="Keep it grim.")
            app.api.stories.settings.update(story, "shared_reminder", enabled=True)
            wait_until(
                lambda: said(
                    app,
                    "orchestrator",
                    f"submits warm-up (story {story}): the shared_reminder setting changed",
                )
            )
            warmed = len(warm_ups_finished(app, story))
            app.api.shared_reminder.update(text="Keep it bright.")
            wait_until(lambda: len(warm_ups_finished(app, story)) > warmed)
            assert said(
                app, "orchestrator", f"submits warm-up (story {story}): the shared reminder changed"
            )
        finally:
            app.close()


@pytest.mark.usefixtures("shallow_warm_ups", "quick_reviews")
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
                f"after extractor (story {story}): warm-up isn't triggered — "
                "the turns' window is unknown: no turn was played on it"
            ) in by(app, "orchestrator")
            assert not [body for body in server.requests if body.get("max_tokens") == 1]
        finally:
            app.close()

    def test_a_pass_on_the_turns_engine_is_followed_whatever_it_closed(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        # the engine read the pass: it holds the story's request no more
        app = local(server, tmp_path)
        try:
            for i in range(3):
                app.play(f"Turn number {i}.")
            wait_until(lambda: review_ended(app))  # its warm-up the only one after the pass
            server.script = garbled_analysis
            app.play("/extract")  # the pass fails on what it cannot read
            story = app.story_id
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
            assert any(
                line.startswith(f"after extractor (story {story}): submits warm-up")
                for line in by(app, "orchestrator")
            )
        finally:
            app.close()


class TestWarmUpOnAChange:
    """A write changing what the next request reads asks the warm-up's
    rule, at its real depth: a change more than twenty turns from the
    end warms the story the engine last served; a nearer one, another
    story's, or one where the story's warm-up is off does not."""

    def test_a_premise_changed_far_back_warms_the_story(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app, story = long_story(server, tmp_path)
        try:
            app.api.stories.update(story, premise="Rain on the old town.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
            submitted = f"submits warm-up (story {story}): the premise changed: the next request"
            assert said(app, "orchestrator", submitted)
            warmed = [body for body in server.requests if body.get("max_tokens") == 1][-1]
            assert scripted.content_text(warmed["messages"][0]) == "Rain on the old town."
        finally:
            app.close()

    def test_a_message_edited_far_back_warms_it_and_one_near_the_end_does_not(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app, story = long_story(server, tmp_path)
        try:
            rows = app.messages
            app.api.stories.messages.update(story, rows[-2].id, body="I wait by the gate.")
            time.sleep(0.3)
            assert warm_ups_finished(app, story) == []
            app.api.stories.messages.update(story, rows[2].id, body="I waited by the well.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
            assert said(
                app, "orchestrator", f"submits warm-up (story {story}): a message was edited"
            )
        finally:
            app.close()

    def test_a_tool_in_the_system_message_warms_it_and_one_at_a_depth_does_not(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app, story = long_story(server, tmp_path)
        try:
            # its prompt rides before the reader's latest lines: near the end
            app.api.stories.settings.update(story, "questions", enabled=True)
            app.api.shared_reminder.update(text="Keep it grim.")
            app.api.stories.settings.update(story, "shared_reminder", enabled=True)
            time.sleep(0.3)
            assert warm_ups_finished(app, story) == []
            app.api.stories.settings.update(
                story, "questions", values={"position": InjectionPosition()}
            )
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
            assert said(
                app,
                "orchestrator",
                f"submits warm-up (story {story}): the questions setting changed",
            )
        finally:
            app.close()

    def test_a_prompt_rewritten_warms_the_story_the_engine_holds_though_it_names_none(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app, story = long_story(server, tmp_path)
        try:
            system = {"position": InjectionPosition()}
            app.api.stories.settings.update(story, "questions", enabled=True, values=system)
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
            # every story's prompt, rewritten in the system message
            app.api.tools.prompt.update("questions", text="Ask one question, plainly.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 2)
            assert said(
                app,
                "orchestrator",
                f"submits warm-up (story {story}): the tool_questions_prompt changed",
            )
        finally:
            app.close()

    def test_after_a_warm_up_the_engine_holds_what_it_warmed(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        # a later change near the end is read again by the next turn itself
        app, story = long_story(server, tmp_path)
        try:
            app.api.stories.update(story, premise="Rain on the old town.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
            rows = app.messages
            app.api.stories.messages.update(story, rows[-2].id, body="I wait by the gate.")
            time.sleep(0.3)
            assert len(warm_ups_finished(app, story)) == 1
        finally:
            app.close()

    def test_a_review_of_the_whole_story_leaves_the_engine_holding_the_story(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        # it sent the turn's own request up to its cut: nothing to warm
        app, story = long_story(server, tmp_path)
        try:
            supervised(app)
            app.api.stories.settings.update(story, "supervisor", enabled=True)
            reply = app.messages[-1]
            app.api.stories.review.create(story, message_id=reply.id, mode=AgentContextMode.FULL)
            wait_until(lambda: app.api.stories.review.get(story).status == "done")
            wait_until(lambda: said(app, "orchestrator", f"after supervisor (story {story}"))
            time.sleep(0.3)
            assert warm_ups_finished(app, story) == []
        finally:
            app.close()

    def test_a_review_of_the_last_messages_leaves_it_holding_nothing_of_the_story(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        # a request of its own, read on the same engine: the story is warmed after it
        app, story = long_story(server, tmp_path)
        try:
            supervised(app)
            app.api.stories.settings.update(story, "supervisor", enabled=True)
            reply = app.messages[-1]
            app.api.stories.review.create(story, message_id=reply.id, mode=AgentContextMode.SHORT)
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
            assert any(
                line.startswith(f"after supervisor (story {story},") and ": submits warm-up" in line
                for line in by(app, "orchestrator")
            )
        finally:
            app.close()

    def test_none_for_a_story_the_engine_does_not_hold(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app, story = long_story(server, tmp_path)
        try:
            app.play("/new")
            other = app.ensure_story()
            app.api.stories.update(other, premise="Elsewhere.")
            app.api.stories.update(story, premise="Back here.")  # held still: the last served
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
            assert not said(app, "orchestrator", f"submits warm-up (story {other})")
        finally:
            app.close()

    def test_none_where_the_storys_warm_up_is_off(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        app, story = long_story(server, tmp_path)
        try:
            app.api.stories.settings.update(story, "warm_up", enabled=False)
            app.api.stories.update(story, premise="Rain on the old town.")
            time.sleep(0.3)
            assert warm_ups_finished(app, story) == []
        finally:
            app.close()

    @pytest.mark.usefixtures("shallow_warm_ups")
    def test_a_model_loaded_on_the_engine_leaves_it_holding_nothing_of_the_story(
        self, tmp_path: Path
    ) -> None:
        server = scripted.ModelServer(models=("alpha", "beta"), managed=True)
        root = tmp_path / "state"
        set_config_provider(root, server, name="ollama")
        app = launch(root, server, spec="ollama/alpha")
        try:
            story = app.ensure_story()
            app.api.stories.settings.update(story, "supervisor", enabled=False)
            for turn in range(3):
                app.play(f"Turn number {turn}.")
            last = app.messages[-1]
            # an edit near the end: the next turn reads it again itself
            app.api.stories.messages.update(story, last.id, body="The lamp hissed.")
            time.sleep(0.3)
            assert warm_ups_finished(app, story) == []
            app.api.providers.models.update("ollama", "beta", loaded=True)
            app.api.stories.messages.update(story, last.id, body="The lamp went out.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
        finally:
            app.close()
            server.close()

    @pytest.mark.usefixtures("shallow_warm_ups")
    def test_a_model_unloaded_on_the_engine_leaves_it_holding_nothing_of_the_story(
        self, tmp_path: Path
    ) -> None:
        server = scripted.ModelServer(models=("alpha", "beta"), managed=True)
        root = tmp_path / "state"
        set_config_provider(root, server, name="ollama")
        app = launch(root, server, spec="ollama/alpha")
        try:
            story = app.ensure_story()
            app.api.stories.settings.update(story, "supervisor", enabled=False)
            app.api.providers.models.update("ollama", "beta", loaded=True)
            for turn in range(3):
                app.play(f"Turn number {turn}.")
            last = app.messages[-1]
            # an edit near the end: the next turn reads it again itself
            app.api.stories.messages.update(story, last.id, body="The lamp hissed.")
            time.sleep(0.3)
            assert warm_ups_finished(app, story) == []
            app.api.providers.models.update("ollama", "beta", loaded=False)
            app.api.stories.messages.update(story, last.id, body="The lamp went out.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
        finally:
            app.close()
            server.close()


@pytest.mark.usefixtures("shallow_warm_ups")
class TestWarmUpAfterAUserCall:
    """A card written from its pictures and dictation are read on the
    turns' engine: it holds nothing of the story after them, so the next
    change to the story's request warms it, near the end or not."""

    def test_a_card_written_from_its_pictures_leaves_the_engine_holding_nothing(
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
            story, last = three_turns(app)
            app.api.stories.messages.update(story, last.id, body="The lamp hissed.")
            time.sleep(0.3)
            assert warm_ups_finished(app, story) == []
            card = app.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg").value.card
            app.api.cards.generation.create(card.id)
            app.api.stories.messages.update(story, last.id, body="The lamp went out.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
        finally:
            app.close()
            server.close()

    def test_dictation_on_the_engine_leaves_it_holding_nothing(self, tmp_path: Path) -> None:
        server = scripted.ModelServer(models=("test-model", "stt"))
        server.status = True
        server.types = {"test-model": "llm", "stt": "audio_stt"}
        root = tmp_path / "state"
        set_config_provider(root, server, name="omlx")
        app = launch(root, server, spec="omlx/test-model")
        try:
            app.api.app.update(models={ModelRole.DICTATION: ModelRef("omlx", "stt")})
            story, last = three_turns(app)
            app.api.stories.messages.update(story, last.id, body="The lamp hissed.")
            time.sleep(0.3)
            assert warm_ups_finished(app, story) == []
            app.api.app.dictation.create(audio=RECORDING, audio_format="wav")
            app.api.stories.messages.update(story, last.id, body="The lamp went out.")
            wait_until(lambda: len(warm_ups_finished(app, story)) == 1)
        finally:
            app.close()
            server.close()


# ---------- helpers ----------


class TestIllustrator:
    def test_reading_the_whole_story_it_goes_on_from_the_next_turns_request(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            assert AgentOrchestrator(app.backend).illustrate(story, reply.id) is not None
            wait_for_picture(app, reply.id)
            (call,) = illustrator_calls(server)
            turn = scripted.chat_request(server, "I climb the stairs.")["messages"]
            # the turn's request as sent, the reply after it, then the prompt
            assert call["messages"][: len(turn)] == turn
            assert scripted.content_text(call["messages"][len(turn)]) == reply.body
            last = call["messages"][-1]
            assert last["role"] == "user"
            assert scripted.content_text(last).startswith("ILLUSTRATE the whole story")
            assert said(app, "illustrator", f"asking (story {story}, message {reply.id}, full)")
            purposes = {row.purpose for row in app.api.usage.get(story_id=story).rows}
            assert "illustrator-full" in purposes and "illustrator-short" not in purposes
        finally:
            app.close()

    def test_reading_the_last_messages_its_prompt_holds_them_at_its_mark(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        # an engine that cannot say where it runs is read as one elsewhere
        app = illustrated(server, drawing, tmp_path, provider="generic")
        try:
            story = illustrating(app)
            app.api.stories.update(story, premise="A quiet mystery.")
            app.play("I climb the stairs.")
            app.play("I open the door.")
            reply = app.messages[-1]
            AgentOrchestrator(app.backend).illustrate(story, reply.id)
            wait_for_picture(app, reply.id)
            (call,) = illustrator_calls(server)
            sent = [(m["role"], scripted.content_text(m)) for m in call["messages"]]
            first_role, first = sent[0]
            assert first_role == "user" and first.startswith("ILLUSTRATE the last messages")
            assert "PREMISE A quiet mystery." in first
            # the prompt's text, then the first player's line as it was sent
            assert first.endswith("LAST\n\nI climb the stairs.")
            assert ("assistant", reply.body) in sent
            assert sent[-1][0] == "user" and sent[-1][1].startswith("DRAW")
            assert said(app, "illustrator", f"asking (story {story}, message {reply.id}, short)")
            purposes = {row.purpose for row in app.api.usage.get(story_id=story).rows}
            assert "illustrator-short" in purposes and "illustrator-full" not in purposes
        finally:
            app.close()

    def test_the_engine_holds_the_model_to_a_whole_structured_prompt(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            AgentOrchestrator(app.backend).illustrate(story, app.messages[-1].id)
            wait_for_picture(app, app.messages[-1].id)
            (call,) = illustrator_calls(server)
            held = call["response_format"]["json_schema"]
            assert held["strict"] is True
            assert held["schema"]["required"] == ["caption", "prompt", "characters"]
            assert held["schema"]["additionalProperties"] is False
        finally:
            app.close()

    def test_the_picture_it_describes_is_drawn_and_kept_as_the_messages(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            AgentOrchestrator(app.backend).illustrate(story, reply.id)
            picture = wait_for_picture(app, reply.id)
            (queued,) = drawing.prompts
            assert "PICTURE Mara on the stairs." in texts_of(queued)
            (noise,) = inputs_of(queued, "RandomNoise")
            for size in inputs_of(queued, "EmptyFlux2LatentImage"):
                # every scene lies wide, as the page's plate does: 16:9
                assert (size["width"], size["height"]) == (1280, 720)
            # no picture sent along: the workflow's reference branches pruned
            assert inputs_of(queued, "LoadImage") == []
            assert picture.prompt_response == STRUCTURED_PROMPT
            assert picture.drawing_request == {
                "positive_prompt": "PICTURE Mara on the stairs.",
                "negative_prompt": "",
                "aspect": "landscape",
                "seed": noise["noise_seed"],
                "references": [],
            }
            assert picture.picture.file.startswith(f"drw-{story:04d}-")
            assert app.store.files.get_picture(picture.picture.file) is not None
            assert (picture.selected, picture.provider, picture.model) == (
                True,
                "comfyui",
                WORKFLOW,
            )
            assert said(app, "illustrator", f"drawn (story {story}, message {reply.id})")
        finally:
            app.close()

    def test_a_message_keeps_the_shape_it_was_first_pictured_in(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            portrait = {"aspect": DrawingAspect.PORTRAIT}
            app.api.stories.settings.update(story, "illustrator", values=portrait)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            orchestrator = AgentOrchestrator(app.backend)
            orchestrator.illustrate(story, reply.id)
            first = wait_for_picture(app, reply.id)
            assert first.drawing_request["aspect"] == "portrait"
            for size in inputs_of(drawing.prompts[-1], "EmptyFlux2LatentImage"):
                assert size["width"] * 4 == size["height"] * 3  # upright, 3:4
            # the story's shape changed since: the message's next picture keeps its own
            square = {"aspect": DrawingAspect.SQUARE}
            app.api.stories.settings.update(story, "illustrator", values=square)
            orchestrator.illustrate(story, reply.id)
            second = wait_for_picture(app, reply.id, other_than=first.id)
            assert second.drawing_request["aspect"] == "portrait"
        finally:
            app.close()

    def test_a_characters_card_portrait_is_sent_along_and_named(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app, characters=("Seraphina",))
            card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
            app.api.stories.cards.create(
                story, card_id=card.id, name=card.name, persona="Alex", expected_head=None
            )
            app.play("I bow.")
            reply = app.messages[-1]
            AgentOrchestrator(app.backend).illustrate(story, reply.id)
            picture = wait_for_picture(app, reply.id)
            held = app.store.cards.get(card.id)
            assert held is not None
            portrait = held.portraits[0].file
            stored = app.store.files.get_picture(portrait)
            assert stored is not None
            ((uploaded, data),) = drawing.uploads
            assert data == stored[0]
            (queued,) = drawing.prompts
            assert [each["image"] for each in inputs_of(queued, "LoadImage")] == [uploaded]
            assert "PICTURE Mara on the stairs. [1: Seraphina]" in texts_of(queued)
            assert picture.drawing_request["references"] == [portrait]
        finally:
            app.close()

    def test_the_storys_addition_follows_the_picture_and_its_negative_prompt_is_kept(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.api.stories.settings.update(
                story,
                "illustrator",
                values={"prompt_addon": "oil painting", "negative_prompt": "blurry"},
            )
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            AgentOrchestrator(app.backend).illustrate(story, reply.id)
            picture = wait_for_picture(app, reply.id)
            (queued,) = drawing.prompts
            assert "PICTURE Mara on the stairs. oil painting" in texts_of(queued)
            assert picture.drawing_request["negative_prompt"] == "blurry"
        finally:
            app.close()

    def test_drawn_again_it_sends_what_was_sent_with_a_new_seed_its_prompt_edited(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            orchestrator = AgentOrchestrator(app.backend)
            orchestrator.illustrate(story, reply.id)
            first = wait_for_picture(app, reply.id)
            assert orchestrator.redraw(story, first.id, "A lantern on the stairs.") is not None
            second = wait_for_picture(app, reply.id, other_than=first.id)
            assert "A lantern on the stairs." in texts_of(drawing.prompts[-1])
            assert second.drawing_request["positive_prompt"] == "A lantern on the stairs."
            assert second.drawing_request["seed"] != first.drawing_request["seed"]
            unchanged = ("negative_prompt", "aspect", "references")
            assert all(second.drawing_request[k] == first.drawing_request[k] for k in unchanged)
            assert second.prompt_response == first.prompt_response
            assert len(illustrator_calls(server)) == 1  # a redraw asks no model
            again = app.store.illustrations.get(first.id)
            assert again is not None and not again.selected
        finally:
            app.close()

    def test_stopped_while_it_draws_nothing_is_kept_and_comfyui_is_told(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            drawing.hold.set()
            orchestrator = AgentOrchestrator(app.backend)
            orchestrator.illustrate(story, reply.id)
            assert drawing.queued.wait(PATIENCE)
            assert orchestrator.stop_illustrator(story)
            ended = f"finished (story {story}, message {reply.id}): cancelled"
            wait_until(lambda: said(app, "illustrator", ended))
            (prompt_id,) = drawing.interrupted
            assert ("/queue", {"delete": [prompt_id]}) in drawing.posts
            drawing.release()
            assert app.store.illustrations.list(story) == []
            assert said(app, "orchestrator", f"cancels illustrator (story {story}")
        finally:
            app.close()

    def test_its_progress_and_a_preview_are_followed_while_it_draws(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            drawing.pause.set()
            orchestrator = AgentOrchestrator(app.backend)
            orchestrator.illustrate(story, reply.id)
            wait_until(lambda: getattr(orchestrator.drawing_progress(story), "preview", None))
            progress = orchestrator.drawing_progress(story)
            assert progress is not None
            assert (progress.step, progress.total, progress.preview) == (1, STEPS, PREVIEW)
            drawing.resume()
            wait_for_picture(app, reply.id)
            assert orchestrator.drawing_progress(story) is None  # forgotten as it ends
        finally:
            app.close()

    def test_without_its_websocket_comfyuis_history_is_followed(
        self, server: scripted.ModelServer, tmp_path: Path
    ) -> None:
        drawing = DrawingServer(can_serve_websocket=False)
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            AgentOrchestrator(app.backend).illustrate(story, reply.id)
            assert wait_for_picture(app, reply.id).selected
        finally:
            app.close()
            drawing.close()

    def test_a_workflow_comfyui_refuses_keeps_nothing_and_fails_the_drawing(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            drawing.refusal = {
                "error": {"message": "Prompt outputs failed validation"},
                "node_errors": {
                    "3": {
                        "errors": [{"message": "Value not in list", "details": "unet_name: 'x'"}],
                        "class_type": "UNETLoader",
                    }
                },
            }
            AgentOrchestrator(app.backend).illustrate(story, reply.id)
            wait_until(lambda: said(app, "illustrator", f"drawing failed (story {story})"))
            assert any(
                level == "ERROR" and message.startswith("drawing failed")
                for _, level, message in parsed(app, "illustrator")
            )
            assert app.store.illustrations.list(story) == []
        finally:
            app.close()

    def test_a_drawing_is_one_request_in_the_request_log_and_its_answer_the_picture(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app, characters=("Seraphina",))
            card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
            app.api.stories.cards.create(
                story, card_id=card.id, name=card.name, persona="Alex", expected_head=None
            )
            app.play("I bow.")
            AgentOrchestrator(app.backend).illustrate(story, app.messages[-1].id)
            wait_for_picture(app, app.messages[-1].id)
            drawn = [e for e in request_log(app) if e["purpose"] == "drawing"]
            (asked,) = [e for e in drawn if e.get("kind") != "answer"]
            (answer,) = [e for e in drawn if e.get("kind") == "answer"]
            assert asked["provider"] == "comfyui"
            # the prompt as queued, the portrait sent along by the name ComfyUI keeps it under
            assert asked["body"]["prompt"] == drawing.prompts[0]["prompt"]
            (loaded,) = inputs_of(drawing.prompts[0], "LoadImage")
            assert loaded["image"] == drawing.uploads[0][0]
            assert (answer["request_id"], answer["status"]) == (asked["request_id"], "ok")
            assert answer["body"]["text"].startswith("image/png, ")  # its type and size alone
        finally:
            app.close()

    def test_a_story_whose_illustrator_is_off_is_never_illustrated(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.api.stories.settings.update(story, "illustrator", enabled=False)
            app.play("I climb the stairs.")
            assert AgentOrchestrator(app.backend).illustrate(story, app.messages[-1].id) is None
            assert illustrator_calls(server) == [] and drawing.posts == []
        finally:
            app.close()


def long_story(server: scripted.ModelServer, tmp_path: Path) -> tuple[App, int]:
    """The app on an engine of this machine, its story played well past
    the warm-up's depth, the supervisor off — no review beside the turns."""
    app = local(server, tmp_path)
    story = app.ensure_story()
    app.api.stories.settings.update(story, "supervisor", enabled=False)
    for turn in range(15):
        app.play(f"Turn number {turn}.")
    return app, story


def summarized(server: scripted.ModelServer, tmp_path: Path) -> tuple[App, int]:
    """The app on an engine of this machine, its story's closed scene
    summarized in the next request (head 1, tail 2), the supervisor off,
    every warm-up so far finished."""
    root = tmp_path / "state"
    set_config(root, head_messages=1, min_tail_messages=2)
    set_config_provider(root, server, name="llamacpp")
    app = launch(root, server, spec="llamacpp/test-model")
    # off from the start: a review running after the pass would warm it again
    app.api.stories.settings.update(app.ensure_story(), "supervisor", enabled=False)
    story = remembered(app)
    wait_until(lambda: len(warm_ups_finished(app, story)) == 1)  # the pass's own
    app.play("We continue.")
    wait_until(lambda: len(warm_ups_finished(app, story)) == 2)
    return app, story


def three_turns(app: App) -> tuple[int, Any]:
    """Three turns of a story with its supervisor off — no review beside
    them — and its last message."""
    story = app.ensure_story()
    app.api.stories.settings.update(story, "supervisor", enabled=False)
    for turn in range(3):
        app.play(f"Turn number {turn}.")
    return story, app.messages[-1]


def fast_once_asked(server: scripted.ModelServer, line: str) -> None:
    """`server`'s chunk delay back to none once the request whose newest
    message ends with `line` arrives: a slow call kept slow until the turn
    that cuts it has begun, however slow the machine running the scenario."""

    def watch() -> None:
        deadline = time.monotonic() + PATIENCE
        while time.monotonic() < deadline:
            asked = list(server.requests)
            if any(
                scripted.content_text((body.get("messages") or [{}])[-1]).endswith(line)
                for body in asked
            ):
                server.chunk_delay = 0.0
                return
            time.sleep(0.01)

    threading.Thread(target=watch, daemon=True).start()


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


def supervised(
    app: App,
    *,
    question: str = "",
    rules: str = "Report the changes.",
    framing: str = "",
    characters: tuple[str, ...] | list[str] = ("Ilse",),
    otherwise: Callable[[dict[str, Any]], str] = scripted.default_script,
) -> None:
    """The chat's story with the supervisor's templates the file's — each
    way of reading its own prompt, opening with a word of prompts.toml's,
    so the load path is what the reviews are told apart by — the rules
    the file's too, the author's answers, tracker items, the sections
    followed and the names to choose from among them, the state framed
    for the play as `framing` (none by default), and the server answering
    its reviews (`supervisor_script`), every other request as `otherwise`."""
    app.paths.prompts_file.write_text(
        "supervisor_full_prompt = '''SUPERVISE the whole story\n{{current_state}}\n"
        "{{*new_messages}}\nRULES\n{{> supervisor_rules}}'''\n"
        "supervisor_short_prompt = '''SUPERVISE the last messages\n"
        "{{#if premise}}PREMISE {{premise}}\n{{/if}}"
        "{{#if preceding_messages}}EARLIER\n{{*preceding_messages}}\n{{/if}}"
        "STATE {{current_state}}\nNEW\n{{*new_messages}}\nRULES\n{{> supervisor_rules}}'''\n"
        "supervisor_rules_partial = '''{{#each clarifications}}"
        "Asked: {{question}} Answered: {{answer}}\n{{/each}}"
        "{{#each world_trackers}}Item: {{this}}\n{{/each}}"
        "{{#each character_trackers}}Character item: {{this}}\n{{/each}}"
        "{{#each cast}}Name: {{this}}\n{{/each}}"
        "{{#if tracked.conversation}}Conversation followed.\n{{/if}}"
        f"{{{{response_json}}}}\n{rules}'''\n"
        f"state_framing = '''{framing}'''\n",
        encoding="utf-8",
    )
    app.server.script = supervisor_script(question, characters=characters, otherwise=otherwise)


def supervisor_script(
    question: str = "",
    *,
    place: str = "The crypt",
    characters: tuple[str, ...] | list[str] = ("Ilse",),
    otherwise: Callable[[dict[str, Any]], str] = scripted.default_script,
) -> Callable[[dict[str, Any]], str]:
    """Every request answered as `otherwise` answers it, but the
    supervisor's — read as its schema has it — with an update: the place
    named, no day rolled over, `characters` joining the scene (a second
    time changing nothing), and who spoke last."""

    def script(body: dict[str, Any]) -> str:
        if not is_supervisor_call(body):
            return otherwise(body)
        return json.dumps(
            {
                "setting": {"place": place, "time": "", "days_rolled_over": 0},
                "stage": {"joined": list(characters), "left": [], "renamed": {}},
                "conversation": {"spoke": "Ilse", "addressed": "", "next": "", "intervene": ""},
                "question": question,
            }
        )

    return script


def days_script(*, rolled: int, date: str = "") -> Callable[[dict[str, Any]], str]:
    """The supervisor's reviews answered with `rolled` days rolled over —
    and `date` given where one is — the story as `supervisor_script` has
    it; every other request the default way."""
    base = supervisor_script()

    def script(body: dict[str, Any]) -> str:
        if not is_supervisor_call(body):
            return base(body)
        update = json.loads(base(body))
        update["setting"] = {"days_rolled_over": rolled, **({"date": date} if date else {})}
        return json.dumps(update)

    return script


def after_the_tool(then: str) -> Callable[[dict[str, Any]], str]:
    """The chat answered with a call of the system info tool until the
    story carries its result, and with `then` from there; the lore
    prompts the default way."""

    def script(body: dict[str, Any]) -> str:
        newest = scripted.content_text((body.get("messages") or [{}])[-1])
        if is_analyst(body) or newest.startswith(("Combine", "Write ")):
            return scripted.default_script(body)
        return then if "Time: " in newest else TOOL_CALL

    return script


def is_supervisor_call(body: dict[str, Any]) -> bool:
    """Whether a request is a review: one of its messages carries the
    supervisor's prompt."""
    return any(
        scripted.content_text(message).startswith("SUPERVISE")
        or "\n\nSUPERVISE" in scripted.content_text(message)
        for message in body.get("messages") or []
    )


def supervisor_calls(server: scripted.ModelServer) -> list[dict[str, Any]]:
    return [body for body in server.requests if is_supervisor_call(body)]


def ids(app: App) -> list[int]:
    return [message.id for message in app.messages]


def wait_for_state(
    app: App, message_id: int, *, until: Callable[[Any], bool] = lambda found: True
) -> Any:
    """The state stored at `message_id`, once `until` holds of it and the
    story's review has ended: a review stores its state a moment before its
    job ends, and a review asked for in between is refused."""
    deadline = time.monotonic() + PATIENCE
    while True:
        found = app.store.states.get(message_id)
        if found is not None and until(found) and review_ended(app):
            return found
        assert time.monotonic() < deadline, "no state was stored"
        time.sleep(0.05)


def review_ended(app: App) -> bool:
    """Whether the held story's newest review has ended — none this launch
    counts as ended; a review waiting its delay reads as running."""
    try:
        return app.api.stories.review.get(app.story_id).status != "running"
    except NotFound:
        return True


def remembered_settled(app: App) -> int:
    """`remembered`'s story — three turns, then a forced pass closing a
    scene — the last turn's review ended before the pass is asked for: one
    running after the pass's warm-up would leave the engine holding the old
    request, and a second warm-up would follow."""
    for i in range(3):
        app.play(f"Turn number {i}.")
    wait_until(lambda: review_ended(app))
    app.play("/extract")
    return app.story_id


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


def illustrated(
    server: scripted.ModelServer,
    drawing: DrawingServer,
    tmp_path: Path,
    *,
    provider: str = "llamacpp",
) -> App:
    """The app on the scripted server — as an engine of this machine
    unless `provider` says otherwise — drawing by the scripted ComfyUI."""
    root = tmp_path / "state"
    set_config_provider(root, server, name=provider)
    set_drawing_provider(root, drawing.url)
    app = launch(root, server, spec=f"{provider}/{MODEL}")
    # drawn with its Klein, the drawing model kept for every story that names none
    app.api.app.update(models={ModelRole.ILLUSTRATION: ModelRef("comfyui", WORKFLOW)})
    return app


def illustrating(app: App, *, characters: tuple[str, ...] = ("Mara",)) -> int:
    """The chat's story — its supervisor off, no review beside the turns —
    with the illustrator's templates the file's, each way of reading its
    own prompt opening with a word of prompts.toml's, so the load path is
    what its calls are told apart by, and the drawing's too; the server
    answering its prompt jobs (`illustrator_script`). The story's id."""
    story = app.ensure_story()
    app.api.stories.settings.update(story, "supervisor", enabled=False)
    app.paths.prompts_file.write_text(
        "illustrator_full_prompt = '''ILLUSTRATE the whole story\n"
        "{{#each cast}}Name: {{this}}\n{{/each}}DRAW {{response_json}}'''\n"
        "illustrator_short_prompt = '''ILLUSTRATE the last messages\n"
        "{{#if premise}}PREMISE {{premise}}\n{{/if}}{{#each cast}}Name: {{this}}\n{{/each}}"
        "LAST\n{{*last_messages}}\nDRAW {{response_json}}'''\n"
        "drawing_message_prompt = '''PICTURE {{prompt}}"
        "{{#each references}} [{{number}}: {{label}}]{{/each}}'''\n",
        encoding="utf-8",
    )
    app.server.script = illustrator_script(characters)
    return story


def illustrator_script(
    characters: tuple[str, ...],
    otherwise: Callable[[dict[str, Any]], str] = scripted.default_script,
) -> Callable[[dict[str, Any]], str]:
    """Every request answered as `otherwise` answers it, but the
    illustrator's prompt jobs: `STRUCTURED_PROMPT`, `characters` in frame."""

    def script(body: dict[str, Any]) -> str:
        if not is_illustrator_call(body):
            return otherwise(body)
        return json.dumps({**STRUCTURED_PROMPT, "characters": list(characters)})

    return script


def is_illustrator_call(body: dict[str, Any]) -> bool:
    """Whether a request is a prompt job: a message carries its prompt."""
    return any(
        "ILLUSTRATE" in scripted.content_text(message) for message in body.get("messages") or []
    )


def illustrator_calls(server: scripted.ModelServer) -> list[dict[str, Any]]:
    return [body for body in server.requests if is_illustrator_call(body)]


def wait_for_picture(app: App, message_id: int, *, other_than: int | None = None) -> Any:
    """The illustration the message shows, once one other than `other_than`
    is selected and the story's illustrator is idle."""
    story = app.story_id
    assert story is not None

    def shown() -> Any:
        found = app.store.illustrations.get_selected(story, message_id=message_id)
        return found if found is not None and found.id != other_than else None

    wait_until(lambda: shown() is not None)
    return shown()


def request_log(app: App) -> list[dict[str, Any]]:
    """Today's request log, each line parsed."""
    logs = sorted((app.paths.root / "logs").glob("requests-*.jsonl"))
    return [json.loads(line) for path in logs for line in path.read_text().splitlines()]
