"""One supervisor run (`SupervisorRun`), one completion of the model.

Once a reply has landed the model is asked what the messages since the
story's newest state changed, in the shape the state's schema gives it
(`state`); its update, applied to that state's record with the author's
edits laid on (`state.apply_overrides`), is stored at the newest message
(`store.states`), its empty values left out, with the record it makes.

The prompt is a template cut at its split marks (`completion.split_prompt`):
its texts go as the reader's injected turns, and at each split mark the
messages it names, as turns of their own. How much of the story is read
is the job's (`AgentContextMode`). FULL goes on from the play's own
request, cut where the state stands, so an engine holding it reads only
the rest — every input of the chat template the play's, its thinking
level among them — the reply, which that request never sent, composed
here. SHORT is a request of its own: the few messages before the state
and those since, on a local engine only while the model is loaded — a
review never loads one. A review of the whole story that no longer fits
its window reads the last messages instead. The review is asked as every
agent's completion about the story is (`agents.completion`).

Beside the state the model may ask the author one question; the answer
asks again over the same input, every answer so far quoted
(`SupervisorJob.clarifications`), and its state replaces the one that
asked.

A review that gave way stores nothing. `log` (the agents log) stays
content-free: ids and counts, never prose.
"""

import json
import threading
from collections.abc import Mapping, Sequence
from dataclasses import asdict

from otaku.agents.base.run import AgentLog, no_log
from otaku.agents.completion import (
    AgentContextMode,
    AgentStoryCompletion,
    compose_messages,
    split_prompt,
)
from otaku.agents.schema import generate_schema_example
from otaku.agents.supervisor.job import (
    SupervisorJob,
    SupervisorResult,
    SupervisorStatus,
)
from otaku.agents.supervisor.schema import Record, prune
from otaku.agents.supervisor.state import (
    QUESTION,
    apply_overrides,
    apply_update,
    cast,
    read_update,
    scope_in,
    scope_out,
)
from otaku.context.prompt import (
    WireTurn,
    estimate_tokens,
    turns_of,
)
from otaku.logging import LogLevel
from otaku.providers import OpenAIClient, ProviderError
from otaku.store import Store
from otaku.store.schema import Message

# The largest answer, with room to spare: what a review may write.
_ANSWER_TOKENS = 1_024

# Whose the prompt is, as a request names the owner of what it carries
# besides the story, and what its requests and usage are filed under.
_OWNER = "supervisor"

# The messages before the state a short review is shown, as what the
# state holds already — from the first player's line among them.
_SHORT_READ_MESSAGES = 6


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
        self._log = log or no_log
        self._completion = AgentStoryCompletion(
            store,
            client,
            job,
            owner=_OWNER,
            answer_tokens=_ANSWER_TOKENS,
            cancel=cancel,
        )

    def run(self) -> SupervisorResult:
        """The review at the newest row of the job's chain, against the
        newest state on the chain before it — a review asked again
        replaces its own earlier answer — over every message since. Its
        answer, applied to that state's record as the author's edits leave
        it, is stored at the newest
        row with the author's answers it was given. Nothing is stored where
        nothing was played since, the prompt does not fit — the whole
        story's falling back to the last messages first — the model is not
        loaded, the review gave way, or it failed."""
        job = self._job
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
        schema = scope_out(record, job.config)
        values = {
            "current_state": json.dumps(scope_in(record, job.config), ensure_ascii=False),
            "clarifications": [asdict(pair) for pair in job.clarifications],
            "response_json": generate_schema_example(schema),
            "tracked": job.config.tracked,
            "world_trackers": job.config.world_trackers,
            "character_trackers": job.config.character_trackers,
            "cast": cast(record, job.known_names),
            "premise": job.premise,
        }
        head = chain[-1]
        mode = job.mode
        try:
            request = (
                self._build_full_request(new, values)
                if mode is AgentContextMode.FULL
                else self._build_short_request(chain, new, values)
            )
            if request is SupervisorStatus.NO_ROOM and mode is AgentContextMode.FULL:
                # A story filling its window leaves the whole of it no room
                # for the review, for good: its last messages, on their own.
                mode = AgentContextMode.SHORT
                self._log(f"reading the last messages instead (story {job.story_id})")
                request = self._build_short_request(chain, new, values)
            if isinstance(request, SupervisorStatus):
                return SupervisorResult(request, mode=mode)
            self._log(
                f"asking (story {job.story_id}, message {head.id}, {mode.value}): "
                f"{len(new)} message(s) since the record, "
                f"{len(job.clarifications)} answer(s) of the author's"
            )
            raw = self._completion.ask(request, schema, mode)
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
            record=apply_update(record, update, job.config),
            provider=self._client.id,
            model=job.model,
        )
        return SupervisorResult(SupervisorStatus.DONE, update[QUESTION], mode=mode)

    def _build_full_request(
        self, new: Sequence[Message], values: Mapping[str, object]
    ) -> list[WireTurn] | SupervisorStatus:
        """The request reading the whole story: the play's request, cut
        where the state stands, then the prompt with the messages since it
        (`new`) — those the request carried as it carried them, and the
        reply it was answered with, which it never sent, composed as a
        short read's are. Else how the review ends before its call:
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
        messages += compose_messages(new[end:])
        if not any(piece.text.strip() for piece in messages):
            return SupervisorStatus.NOTHING_PLAYED
        pieces = split_prompt(job.full_template, values, owner=_OWNER, new_messages=messages)
        prompt = past_prompt.cut_at(new[start].id).append(*pieces)
        if not self._has_room(prompt.total_tokens):
            return SupervisorStatus.NO_ROOM
        return prompt.as_chat()

    def _build_short_request(
        self, chain: Sequence[Message], new: Sequence[Message], values: Mapping[str, object]
    ) -> list[WireTurn] | SupervisorStatus:
        """The request reading the story's last messages, one of its own:
        the prompt with the few messages before the state and those since
        it (`new`). Else how the review ends before its call: nothing
        played, no room, or a local engine not running the model."""
        job = self._job
        messages = compose_messages(new)
        if not any(piece.text.strip() for piece in messages):
            return SupervisorStatus.NOTHING_PLAYED
        window = compose_messages(chain[: len(chain) - len(new)][-_SHORT_READ_MESSAGES:])
        # from a player's line: a reply without the line it answers is half
        # an exchange
        line = next((at for at, piece in enumerate(window) if piece.role == "user"), None)
        preceding = window[line:] if line is not None else []
        pieces = split_prompt(
            job.short_template,
            values,
            owner=_OWNER,
            preceding_messages=preceding,
            new_messages=messages,
        )
        if not self._has_room(sum(estimate_tokens(piece.text) for piece in pieces)):
            return SupervisorStatus.NO_ROOM
        if self._completion.is_unloaded():
            self._log(f"skipped (story {job.story_id}): the model is not loaded", LogLevel.WARNING)
            return SupervisorStatus.NOT_LOADED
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
