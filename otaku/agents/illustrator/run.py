"""The illustrator's two runs: the prompt job, what to draw of a moment
(`IllustratorPromptRun`), one completion of the model, and one drawing
(`IllustratorDrawRun`), one ask of a drawing engine.

The prompt job reads the story as it stands at the message pictured, its
last, then its prompt, which asks for a picture of that message: the
whole story, the story's own prompt as a turn would send it after the
message (FULL), or the story's last few messages (SHORT), as the job says
(`AgentContextMode`) — the whole story falling back to its last messages
where it no longer fits. It is asked as every agent's completion about
the story is (`agents.completion`).

A drawing tells its progress as the engine gives it, and is stopped as
the job is (`cancel`), the engine told to stop where it can be.

`log` (the agents log) stays content-free: ids, counts and the seed,
never prose.
"""

import threading
from collections.abc import Callable, Mapping

from otaku.agents.base.run import AgentLog, no_log
from otaku.agents.completion import (
    AgentContextMode,
    AgentStoryCompletion,
    compose_messages,
    split_prompt,
)
from otaku.agents.illustrator.job import (
    IllustratorDrawJob,
    IllustratorPromptJob,
    IllustratorResult,
    IllustratorStatus,
)
from otaku.agents.illustrator.prompt import (
    STRUCTURED_PROMPT_SCHEMA,
    build_response_schema,
    parse_structured_prompt,
)
from otaku.agents.schema import generate_schema_example
from otaku.context.prompt import (
    WireTurn,
    estimate_tokens,
    turns_of,
)
from otaku.logging import LogLevel
from otaku.providers import DrawingProgress, DrawingStoppedError, OpenAIClient, ProviderError
from otaku.store import Store

# The largest response, with room to spare: what a prompt job may write.
_ANSWER_TOKENS = 1_024

# Whose the prompt is, as a request names the owner of what it carries
# besides the story, and what its requests and usage are filed under.
_OWNER = "illustrator"

# The messages before the one pictured a short read shows — from the first
# player's line among them.
_SHORT_READ_MESSAGES = 6


class IllustratorPromptRun:
    """One prompt job — the job's — plus the channels it reports through.
    `run` is the whole of it."""

    def __init__(
        self,
        store: Store,
        client: OpenAIClient,
        job: IllustratorPromptJob,
        *,
        cancel: threading.Event | None = None,
        log: AgentLog | None = None,
    ) -> None:
        self._job = job
        self._log = log or no_log
        self._completion = AgentStoryCompletion(
            store,
            client,
            job,
            owner=_OWNER,
            answer_tokens=_ANSWER_TOKENS,
            cancel=cancel,
        )

    def run(self) -> IllustratorResult:
        """What to draw of the story as it stands at the job's newest
        message: its structured prompt. Nothing where nothing was played,
        the prompt does not fit — the whole story's falling back to the
        last messages first — the model is not loaded, the prompt job gave
        way, or it failed."""
        job = self._job
        schema = build_response_schema(STRUCTURED_PROMPT_SCHEMA["properties"])
        values = {
            "response_json": generate_schema_example(schema),
            "cast": list(job.known_names),
            "premise": job.premise,
        }
        mode = job.mode
        try:
            request = (
                self._build_full_request(values)
                if mode is AgentContextMode.FULL
                else self._build_short_request(values)
            )
            if request is IllustratorStatus.NO_ROOM and mode is AgentContextMode.FULL:
                # A story filling its window leaves the whole of it no room
                # for the prompt job, for good: its last messages, on their own.
                mode = AgentContextMode.SHORT
                self._log(f"reading the last messages instead (story {job.story_id})")
                request = self._build_short_request(values)
            if isinstance(request, IllustratorStatus):
                return IllustratorResult(request, mode=mode)
            self._log(f"asking (story {job.story_id}, message {job.message_id}, {mode.value})")
            raw = self._completion.ask(request, schema, mode)
            if raw is None:
                return IllustratorResult(IllustratorStatus.CANCELLED, mode=mode)
            structured_prompt = parse_structured_prompt(raw)
        except (ProviderError, ValueError) as e:
            self._log(f"call failed (story {job.story_id}): {type(e).__name__}", LogLevel.ERROR)
            return IllustratorResult(
                IllustratorStatus.FAILED, error=str(e) or type(e).__name__, mode=mode
            )
        self._log(
            f"prompt written (story {job.story_id}, message {job.message_id}): "
            f"{len(structured_prompt.characters)} character(s) in frame"
        )
        return IllustratorResult(
            IllustratorStatus.WRITTEN, structured_prompt=structured_prompt, mode=mode
        )

    def _build_full_request(
        self, values: Mapping[str, object]
    ) -> list[WireTurn] | IllustratorStatus:
        """The request reading the whole story: the story's own prompt as a
        turn would send it after the message pictured, then the prompt.
        Else how the prompt job ends before its call: nothing played, or
        no room."""
        job = self._job
        story_prompt = job.past_prompt
        assert story_prompt is not None  # a read of the whole story goes on from one
        if not any(piece.metadata.message_id is not None for piece in story_prompt.pieces):
            return IllustratorStatus.NOTHING_PLAYED
        prompt = story_prompt.append(*split_prompt(job.full_template, values, owner=_OWNER))
        if not self._has_room(prompt.total_tokens):
            return IllustratorStatus.NO_ROOM
        return prompt.as_chat()

    def _build_short_request(
        self, values: Mapping[str, object]
    ) -> list[WireTurn] | IllustratorStatus:
        """The request reading the story's last messages, one of its own:
        the prompt with the few before the message pictured, from a
        player's line, and that message last, at its split mark. Else how
        the prompt job ends before its call: nothing played, no room, or a
        local engine not running the model."""
        job = self._job
        chain = [row for row in job.messages if row.id]
        window = compose_messages(chain[-_SHORT_READ_MESSAGES - 1 :])
        if not any(piece.text.strip() for piece in window):
            return IllustratorStatus.NOTHING_PLAYED
        # from a player's line: a reply without the line it answers is half
        # an exchange
        line = next((at for at, piece in enumerate(window) if piece.role == "user"), 0)
        pieces = split_prompt(job.short_template, values, owner=_OWNER, last_messages=window[line:])
        if not self._has_room(sum(estimate_tokens(piece.text) for piece in pieces)):
            return IllustratorStatus.NO_ROOM
        if self._completion.is_unloaded():
            self._log(f"skipped (story {job.story_id}): the model is not loaded", LogLevel.WARNING)
            return IllustratorStatus.NOT_LOADED
        return turns_of(pieces)

    def _has_room(self, tokens: int) -> bool:
        """Whether a prompt of `tokens` and its answer fit the context the
        job must fit; said in the log where not."""
        in_force = self._job.context_in_force
        if in_force is None or tokens + self._completion.max_tokens <= in_force:
            return True
        self._log(
            f"no room (story {self._job.story_id}): {tokens} tokens and the answer "
            f"do not fit {in_force}",
            LogLevel.WARNING,
        )
        return False


class IllustratorDrawRun:
    """One drawing — the job's — told its progress, stopped by `cancel`."""

    def __init__(
        self,
        job: IllustratorDrawJob,
        *,
        cancel: threading.Event | None = None,
        log: AgentLog | None = None,
        say: Callable[[str], None] | None = None,
    ) -> None:
        self._job = job
        self._cancel = cancel or threading.Event()
        self._log = log or no_log
        self._say = say or (lambda line: None)

    def run(self) -> IllustratorResult:
        """The picture the job asks for, drawn — what the model takes asked
        first where the prompt is written for the pictures sent: its
        result; cancelled where the job was stopped, failed where the
        engine could not draw."""
        job = self._job
        drawing = job.drawing_client.drawing
        assert drawing is not None  # the job is made for a client that draws
        try:
            request = job.drawing_request
            if job.compose_prompt is not None:
                request = job.compose_request(drawing.describe(job.drawing_model).references)
            self._log(
                f"drawing (story {job.story_id}, {job.subject.label}) with "
                f"{job.drawing_client.config.name}/{job.drawing_model}: "
                f"seed {request.seed}, {len(request.references)} reference(s), "
                f"{request.aspect.value}"
            )
            drawing_result = drawing.draw(
                job.drawing_model, request, cancelled=self._cancel, on_progress=self._progress
            )
        except DrawingStoppedError:
            return IllustratorResult(IllustratorStatus.CANCELLED)
        except ProviderError as e:
            self._log(f"drawing failed (story {job.story_id}): {type(e).__name__}", LogLevel.ERROR)
            return IllustratorResult(IllustratorStatus.FAILED, error=str(e) or type(e).__name__)
        self._log(
            f"drawn (story {job.story_id}, {job.subject.label}): "
            f"{drawing_result.references} reference(s) sent, {len(drawing_result.data)} bytes"
        )
        return IllustratorResult(
            IllustratorStatus.DRAWN, drawing_result=drawing_result, drawing_request=request
        )

    def _progress(self, progress: DrawingProgress) -> None:
        """The engine's progress, told to the job and said on the status
        line."""
        self._job.on_progress(progress)
        if progress.total:
            self._say(f"drawing… {progress.step}/{progress.total}")
