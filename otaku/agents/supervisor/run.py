"""One supervisor run (`SupervisorRun`), one call to the model.

Once a reply has landed the model is asked what the messages since the
story's newest state changed, in the shape the state's schema gives it
(`state`); its update, applied to that state's record with the author's
edits laid on (`state.apply_overrides`), is stored at the newest message
(`store.states`), its empty values left out, with the record it makes.

The prompt is a template cut at its split marks (`templating.split`):
its texts go as the reader's injected turns, and at each split mark the
messages it names, as turns of their own. How the story is read is the
job's (`SupervisorMode`). FULL goes on from the play's own request, cut
where the state stands, so an engine holding it reads only the rest —
every input of the chat template the play's, its thinking level among
them — the reply, which that request never sent, composed here. TAIL is
a request of its
own: the few messages before the state and those since, on a local
engine only while the model is loaded — a review never loads one. A
review of the whole story that no longer fits its window reads the last
messages instead.

Beside the state the model may ask the author one question; the answer
asks again over the same input, every answer so far quoted
(`SupervisorJob.clarifications`), and its state replaces the one that
asked.

The call gives way to the reader (`cancel`) at each piece of the answer,
never before the first: an engine reading a prompt does not hear a
hang-up until its batch is read. A call that gave way stores nothing.
`log` (the agents log) stays content-free: ids and counts, never prose.
"""

import json
import threading
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace

from otaku import templating
from otaku.agents.base.run import AgentLog, no_log
from otaku.agents.supervisor.job import (
    SupervisorJob,
    SupervisorMode,
    SupervisorResult,
    SupervisorStatus,
)
from otaku.agents.supervisor.schema import Record, Schema, prune, response_json
from otaku.agents.supervisor.state import (
    QUESTION,
    apply_overrides,
    apply_update,
    cast,
    read_update,
    scope_in,
    scope_out,
)
from otaku.context.assembler import wire_text
from otaku.context.prompt import (
    JoinType,
    PromptPiece,
    PromptPieceMetadata,
    Provenance,
    WireTurn,
    estimate_tokens,
    turns_of,
)
from otaku.context.tools import ToolSet
from otaku.logging import LogLevel
from otaku.providers import (
    Locality,
    ModelState,
    OpenAIClient,
    ProviderError,
    Stats,
    Text,
    reasoning,
)
from otaku.store import Store
from otaku.store.schema import Message

# The largest answer, with room to spare: what a call may write.
_ANSWER_TOKENS = 1_024

# What a call that thinks may spend before its answer, on top of it.
_THINKING_TOKENS = 2_048

# The messages before the state a review of the story's last messages is
# shown, as what the state holds already — from the first player's line
# among them.
_TAIL_MODE_CONTEXT = 6

# What each way of reading files its requests and its usage under.
_PURPOSES = {SupervisorMode.FULL: "supervisor-full", SupervisorMode.TAIL: "supervisor-tail"}

# Whose the prompt is, as a request names the owner of what it carries
# besides the story.
_OWNER = "supervisor"

# Null-object cancel: a caller passes a real Event or nothing.
_NEVER_CANCELLED = threading.Event()


class SupervisorRun:
    """One review — the job's — plus the channels it reports through.
    `run` is the whole of it."""

    def __init__(
        self,
        store: Store,
        client: OpenAIClient,
        job: SupervisorJob,
        *,
        cancel: threading.Event | None = None,
        log: AgentLog | None = None,
    ) -> None:
        self._store = store
        self._client = client
        self._job = job
        self._cancel = cancel or _NEVER_CANCELLED
        self._log = log or no_log

    def run(self) -> SupervisorResult:
        """The review at the newest row of the job's chain, against the
        newest state on the chain before it — a review asked again
        replaces its own earlier answer — over every message since. Its
        answer, applied to that state's record as the author's edits leave
        it, is stored at the newest
        row with the author's answers it was given. Nothing is stored where
        nothing was played since, the prompt does not fit — the whole
        story's falling back to the last messages first — the model is not
        loaded, the call gave way, or it failed."""
        job, settings = self._job, self._job.settings
        chain = [row for row in job.messages if row.id]
        latest = self._store.states.get_latest(job.story_id, [row.id for row in chain[:-1]])
        record: Record = (
            apply_overrides(latest.record, latest.overrides) if latest is not None else {}
        )
        if latest is not None:
            at = next(i for i, row in enumerate(chain) if row.id == latest.message_id)
            new = chain[at + 1 :]
        else:
            # on a chain with no state, the player's last line and what followed
            lines = [i for i, row in enumerate(chain) if row.role == "user"]
            new = chain[lines[-1] :] if lines else chain
        schema = scope_out(record, settings.config)
        values = {
            "current_state": json.dumps(scope_in(record, settings.config), ensure_ascii=False),
            "clarifications": [asdict(pair) for pair in job.clarifications],
            "response_json": response_json(schema),
            "tracked": settings.config.tracked,
            "world_trackers": settings.config.world_trackers,
            "character_trackers": settings.config.character_trackers,
            "cast": cast(record, job.known_names),
            "premise": job.premise,
        }
        head = chain[-1]
        mode = settings.mode
        try:
            request = (
                self._full_mode_request(new, values)
                if mode is SupervisorMode.FULL
                else self._tail_mode_request(chain, new, values)
            )
            if request is SupervisorStatus.NO_ROOM and mode is SupervisorMode.FULL:
                # A story filling its window leaves the whole of it no room
                # for the call, for good: its last messages, on their own.
                mode = SupervisorMode.TAIL
                self._log(f"reading the last messages instead (story {job.story_id})")
                request = self._tail_mode_request(chain, new, values)
            if isinstance(request, SupervisorStatus):
                return SupervisorResult(request, mode=mode)
            self._log(
                f"asking (story {job.story_id}, message {head.id}, {mode.value}): "
                f"{len(new)} message(s) since the record, "
                f"{len(job.clarifications)} answer(s) of the author's"
            )
            raw = self._ask(request, _max_tokens(job.thinking_level), schema, _PURPOSES[mode])
            if raw is None:
                return SupervisorResult(SupervisorStatus.CANCELLED, mode=mode)
            update = read_update(raw, schema)
        except (ProviderError, ValueError) as e:
            self._log(f"call failed (story {job.story_id}): {type(e).__name__}", LogLevel.ERROR)
            return SupervisorResult(
                SupervisorStatus.FAILED, error=str(e) or type(e).__name__, mode=mode
            )
        stored = prune(update)
        if job.clarifications:
            stored["clarifications"] = [asdict(pair) for pair in job.clarifications]
        self._store.states.set(
            job.story_id,
            head.id,
            update=stored,
            record=apply_update(record, update, settings.config),
            provider=self._client.id,
            model=job.model,
        )
        return SupervisorResult(SupervisorStatus.DONE, update[QUESTION], mode=mode)

    def _full_mode_request(
        self, new: Sequence[Message], values: Mapping[str, object]
    ) -> list[WireTurn] | SupervisorStatus:
        """The request reading the whole story: the play's request, cut
        where the state stands, then the prompt with the messages since it
        (`new`) — those the request carried as it carried them, and the
        reply it was answered with, which it never sent, composed as the
        tail's are (`_composed`). Else how the review ends before its call:
        nothing played, or no room."""
        job = self._job
        past_prompt = job.past_prompt
        assert past_prompt is not None  # a review of the whole story goes on from one
        sent_ids = {piece.metadata.message_id for piece in past_prompt.pieces}
        carried = [at for at, row in enumerate(new) if row.id in sent_ids]
        # Before the first it carries, one it summarizes is the story so far;
        # after the last, the reply.
        start, end = (carried[0], carried[-1] + 1) if carried else (0, 0)
        ids = {row.id for row in new[start:end]}
        messages = [piece for piece in past_prompt.pieces if piece.metadata.message_id in ids]
        messages += _composed(new[end:])
        if not any(piece.text.strip() for piece in messages):
            return SupervisorStatus.NOTHING_PLAYED
        pieces = _prompt_pieces(job.settings.full_template, values, new_messages=messages)
        prompt = past_prompt.cut_at(new[start].id).append(*pieces)
        if not self._fits(prompt.total_tokens):
            return SupervisorStatus.NO_ROOM
        return prompt.as_chat()

    def _tail_mode_request(
        self, chain: Sequence[Message], new: Sequence[Message], values: Mapping[str, object]
    ) -> list[WireTurn] | SupervisorStatus:
        """The request reading the story's last messages, one of its own:
        the prompt with the few messages before the state and those since
        it (`new`). Else how the review ends before its call: nothing
        played, no room, or a local engine not running the model."""
        job = self._job
        messages = _composed(new)
        if not any(piece.text.strip() for piece in messages):
            return SupervisorStatus.NOTHING_PLAYED
        window = _composed(chain[: len(chain) - len(new)][-_TAIL_MODE_CONTEXT:])
        # from a player's line: a reply without the line it answers is half
        # an exchange
        line = next((at for at, piece in enumerate(window) if piece.role == "user"), None)
        preceding = window[line:] if line is not None else []
        pieces = _prompt_pieces(
            job.settings.tail_template, values, preceding_messages=preceding, new_messages=messages
        )
        if not self._fits(sum(estimate_tokens(piece.text) for piece in pieces)):
            return SupervisorStatus.NO_ROOM
        if self._is_unloaded():
            self._log(f"skipped (story {job.story_id}): the model is not loaded", LogLevel.WARNING)
            return SupervisorStatus.NOT_LOADED
        return turns_of(pieces)

    def _fits(self, tokens: int) -> bool:
        """Whether a prompt of `tokens` and its answer fit the context the
        job must fit; said in the log where not."""
        in_force = self._job.context_in_force
        if in_force is None or tokens + _max_tokens(self._job.thinking_level) <= in_force:
            return True
        self._log(
            f"no room (story {self._job.story_id}): {tokens} tokens and the answer "
            f"do not fit {in_force}",
            LogLevel.WARNING,
        )
        return False

    def _is_unloaded(self) -> bool:
        """Whether the model asked is a local engine's that it is not
        running, nor could run without loading it."""
        client, model = self._client, self._job.model
        if client.locality_of(model) is not Locality.LOCAL or not client.models.can_manage:
            return False
        found = client.models.get(model)
        return found is not None and found.state in (ModelState.UNLOADED, ModelState.LOADING)

    def _ask(
        self,
        messages: Sequence[WireTurn],
        max_tokens: int,
        schema: Schema,
        purpose: str,
    ) -> str | None:
        """One completion at the job's thinking level, filed under
        `purpose`: the answer accumulated silently, held to `schema`, its
        usage recorded against the story. None where the call gave way — at
        a piece of the answer, never in the wait for the first — and then
        nothing is recorded."""
        job = self._job
        stream = self._client.completion.chat(
            job.model,
            messages,
            {"temperature": 0, "max_tokens": max_tokens},
            level=job.thinking_level,
            schema=schema,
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
                job.model,
                purpose,
                story_id=job.story_id,
                prompt_tokens=final.prompt_tokens,
                completion_tokens=final.completion_tokens,
                cached_tokens=final.cached_tokens,
                duration_seconds=final.total_seconds,
            )
        return "".join(text)


def _prompt_pieces(
    template: str, values: Mapping[str, object], **messages: Sequence[PromptPiece]
) -> list[PromptPiece]:
    """The prompt `template` as pieces, cut at its split marks
    (`templating.split`): each text between them injected as the
    reader's, and at each split mark the pieces of the messages it names
    (`messages`, read by the template's tests too), as turns of their own."""
    out: list[PromptPiece] = []
    before = ""  # the prompt's text before a split mark
    for part in templating.split(template, **values, **messages):
        if isinstance(part, str):
            if part.strip():
                metadata = PromptPieceMetadata(Provenance.INJECTION, injection_owner=_OWNER)
                out.append(PromptPiece(role="user", text=part.strip(), metadata=metadata))
            before = part
            continue
        placed = list(messages.get(part.name, ()))
        if placed and before.strip():
            # Its seam was to the message before it; after the prompt's text
            # a message opens a paragraph.
            placed[0] = replace(placed[0], join_type=JoinType.PARAGRAPH)
        out += placed
    return out


def _composed(rows: Sequence[Message]) -> list[PromptPiece]:
    """`rows` composed as a request composes them (`assembler.wire_text`),
    every tool call left out and a tool's result with it: the story, not
    how a tool was asked. A card's row is left out too: its body is the
    line that brought the card in, and its character is in the cast."""
    return [
        PromptPiece(
            role=row.role,
            text=wire_text(row, ToolSet(), ""),
            metadata=PromptPieceMetadata(Provenance.MESSAGE, message_id=row.id),
        )
        for row in rows
        if row.role != "tool" and row.kind != "card"
    ]


def _max_tokens(thinking_level: str | None) -> int:
    """What a call at `thinking_level` may write: the largest answer, and
    the thinking before it where it thinks — at a rung, the switch's on, a
    budget above 0; not off, and not at no level, which sends nothing."""
    if thinking_level in (None, "none", "off") or reasoning.budget_of(thinking_level) == 0:
        return _ANSWER_TOKENS
    return _ANSWER_TOKENS + _THINKING_TOKENS
