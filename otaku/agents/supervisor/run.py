"""One supervisor run (`SupervisorRun`), one call to the model.

Once a reply has landed the model is asked what the newest messages
changed — the scene and who left or joined it, who spoke and who speaks
next, how each character stands, the lorebook keys and the picture the
moment calls for, and how the author's own task stands — and its
answer, applied to the state its newest track holds (`track`), is
stored at the story's newest message (`store.tracks`): what the model
answered, and the state there.

What the model is shown to judge by is the story's setting
(`SupervisorMode`). FULL: the play's own request as it was sent, cut
where the state stands — before the first message since it — and then
the question, one message of its own (`supervisor_full_prompt`): the
state, the messages since it quoted, each under who wrote it, the
author's answers and task where there are any, and the rules. The
engine holds the cut request already, so the call costs the reading of
the question and its answer — while every input of the chat template is
the play's, its thinking level among them: another would be another
text from the first token on.

Beside the state the model may ask the author one question. The answer
asks it again over the same input, every answer so far quoted
(`SupervisorJob.clarifications`), and its track replaces the one that
asked.

The call gives way to the reader (`cancel`), looked at as each piece of
the answer arrives and never before the first: an engine reading a
prompt does not hear a hang-up until the batch in hand is read, and a
request sent to it meanwhile is served without the story's cache. A
call that gave way stores nothing. `log` (the agents log) stays
content-free: ids and counts, never prose.
"""

import threading
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from typing import Any

from otaku.agents.base.run import AgentLog, no_log
from otaku.agents.supervisor.job import (
    SupervisorClarification,
    SupervisorJob,
    SupervisorResult,
    SupervisorSettings,
    SupervisorStatus,
)
from otaku.agents.supervisor.track import ANSWER_SCHEMA, apply_answer, read_answer, record_text
from otaku.context import syntax, tools
from otaku.context.prompt import (
    AssembledPrompt,
    PromptPiece,
    PromptPieceMetadata,
    Provenance,
)
from otaku.formatting import render
from otaku.logging import LogLevel
from otaku.providers import OpenAIClient, ProviderError, Stats, Text, reasoning
from otaku.store import Store
from otaku.store.schema import Message

# The largest answer, with room to spare: what a call may write.
_ANSWER_TOKENS = 1_024

# What a call that thinks may spend before its answer, on top of it.
_THINKING_TOKENS = 2_048

# What each way of reading files its requests and its usage under, by
# its `SupervisorMode`'s value.
_PURPOSES = {"full": "supervisor-full", "tail": "supervisor-tail"}

# Whose the question is, as a request names the owner of what it carries
# besides the story.
_OWNER = "supervisor"

# Null-object cancel: a caller passes a real Event or nothing.
_NEVER_CANCELLED = threading.Event()


class SupervisorRun:
    """One story bound to the model asked, plus the channels a call
    reports through. `run` is the whole of one call."""

    def __init__(
        self,
        store: Store,
        client: OpenAIClient,
        model: str,
        story_id: int,
        *,
        settings: SupervisorSettings,
        cancel: threading.Event | None = None,
        log: AgentLog | None = None,
    ) -> None:
        self._store = store
        self._client = client
        self._model = model
        self._story_id = story_id
        self._settings = settings
        self._cancel = cancel or _NEVER_CANCELLED
        self._log = log or no_log

    def run(self, job: SupervisorJob) -> SupervisorResult:
        """Run the supervisor over the story at the newest row of `job`'s chain: the record
        is the newest track on the chain before that row — the one a
        first call is asked against, and a call asked again too, whose
        own earlier answer the new one replaces — the question covers
        every message after it — on a chain with none, the player's last
        line and what followed — and the answer applied to the record is
        stored at the newest row, with the answer as it came and the
        author's answers it was given. Nothing is stored where nothing was
        played since the record, the question does not fit the context,
        the call gave way, or it failed."""
        story, chain = self._story_id, [row for row in job.messages if row.id]
        if not chain:
            return SupervisorResult(SupervisorStatus.CURRENT)
        head = chain[-1]
        record = self._store.tracks.get_latest(story, [row.id for row in chain[:-1]])
        if record is not None:
            at = next(i for i, row in enumerate(chain) if row.id == record.message_id)
            since = chain[at + 1 :]
        else:
            lines = [i for i, row in enumerate(chain) if row.role == "user"]
            since = chain[lines[-1] :] if lines else chain
        # The request is cut before the first of them it sends in its own
        # place; one it summarizes, or carries in the recap, is part of the
        # story so far, and not quoted.
        sent = {piece.metadata.message_id for piece in job.past_prompt.pieces}
        first = next((at for at, row in enumerate(since) if row.id in sent), 0)
        since = since[first:]
        continuation = _continuation(since)
        if not continuation:
            return SupervisorResult(SupervisorStatus.CURRENT)
        state: Mapping[str, Any] = record.state if record is not None else {}
        settings = self._settings
        question = render(
            settings.full_template,
            current_state=record_text(state),
            new_messages=continuation,
            clarifications=_block(
                settings.clarifications_template,
                clarifications=_clarifications_text(job.clarifications),
            ),
            task=_block(settings.task_template, task=settings.task),
            rules=settings.rules_template,
        )
        piece = PromptPiece(
            role="user",
            text=question,
            metadata=PromptPieceMetadata(Provenance.INJECTION, injection_owner=_OWNER),
        )
        prompt = job.past_prompt.cut_at(since[0].id).append(piece)
        max_tokens = _ANSWER_TOKENS + (_THINKING_TOKENS if _thinks(job.thinking_level) else 0)
        in_force = job.context_in_force
        if in_force is not None and prompt.total_tokens + max_tokens > in_force:
            self._log(
                f"no room (story {story}): {prompt.total_tokens} tokens and the answer "
                f"do not fit {in_force}",
                LogLevel.WARNING,
            )
            return SupervisorResult(SupervisorStatus.NO_ROOM)
        self._log(
            f"asking (story {story}, message {head.id}): "
            f"{len(since)} message(s) since the record, "
            f"{len(job.clarifications)} answer(s) of the author's"
        )
        try:
            raw = self._ask(prompt, job.thinking_level, max_tokens)
            if raw is None:
                return SupervisorResult(SupervisorStatus.CANCELLED)
            answer = read_answer(raw)
        except (ProviderError, ValueError) as e:
            self._log(f"call failed (story {story}): {type(e).__name__}", LogLevel.ERROR)
            return SupervisorResult(SupervisorStatus.FAILED, error=str(e) or type(e).__name__)
        stored = dict(answer)
        if job.clarifications:
            stored["clarifications"] = [asdict(pair) for pair in job.clarifications]
        self._store.tracks.add(
            story,
            head.id,
            answer=stored,
            state=apply_answer(state, answer),
            provider=self._client.id,
            model=self._model,
        )
        return SupervisorResult(SupervisorStatus.STORED, answer["question"])

    def _ask(
        self, prompt: AssembledPrompt, thinking_level: str | None, max_tokens: int
    ) -> str | None:
        """The one completion: the answer accumulated silently, its usage
        recorded against the story. None where the call gave way — at a
        piece of the answer, never in the wait for the first — and then
        nothing is recorded."""
        purpose = _PURPOSES[self._settings.mode.value]
        stream = self._client.completion.chat(
            self._model,
            prompt.as_chat(),
            {"temperature": 0, "max_tokens": max_tokens},
            level=thinking_level,
            schema=ANSWER_SCHEMA,
            purpose=purpose,
            watched=False,  # accumulated into a string; nobody watches it
        )
        text: list[str] = []
        final: Stats | None = None
        try:
            for chunk in stream:
                if self._cancel.is_set():
                    return None  # finally closes the stream → the engine stops
                if isinstance(chunk, Text):
                    text.append(chunk.text)
                elif isinstance(chunk, Stats):
                    final = chunk
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                close()
        if final is not None:
            self._store.usage.record(
                self._client.config.name,
                self._model,
                purpose,
                story_id=self._story_id,
                prompt_tokens=final.prompt_tokens,
                completion_tokens=final.completion_tokens,
                cached_tokens=final.cached_tokens,
                duration_seconds=final.total_seconds,
            )
        return "".join(text)


# Who wrote a message, as the question quotes it: the player's lines and
# the narrator's replies. A tool's result is no message of the story's.
_WRITERS = {"user": "Player", "assistant": "Narrator"}


def _continuation(rows: Sequence[Message]) -> str:
    """The messages since the state, as the question quotes them: each
    one's text as the model was sent it, its tool calls left out — what
    was played, not how a tool was asked — under who wrote it, the
    character it is spoken as beside; a blank line between. A tool's
    result is left out with its call, and a row left with no words."""
    quoted: list[str] = []
    for row in rows:
        writer = _WRITERS.get(row.role)
        body = tools.strip(row.body)
        # A cue steers one reply; it is not something that happened.
        text = (
            body
            if row.role == "assistant"
            else syntax.to_wire(replace(row, body=body), is_last=False)
        )
        if writer is None or not text.strip():
            continue
        who = f"{writer} ({row.speaker})" if row.speaker else writer
        quoted.append(f"{who}: {text.strip()}")
    return "\n\n".join(quoted)


def _block(template: str, **filled: str) -> str:
    """A block of the question — `template` with what fills it — ending
    in a blank line, so the next part follows it; "" where it has nothing
    to say, so a question without it reads as if it never had one."""
    if not any(value.strip() for value in filled.values()):
        return ""
    return render(template, **filled).rstrip() + "\n\n"


def _clarifications_text(pairs: Sequence[SupervisorClarification]) -> str:
    """The author's answers so far, each with its question, a blank line
    between."""
    return "\n\n".join(f"Question: {pair.question}\nAnswer: {pair.answer}" for pair in pairs)


def _thinks(thinking_level: str | None) -> bool:
    """Whether a call sent at `thinking_level` thinks before it answers: a
    rung, the switch's on, a budget above 0 — not off, and not no level at
    all, which sends nothing."""
    if thinking_level is None or thinking_level in ("none", "off"):
        return False
    return reasoning.budget_of(thinking_level) != 0
