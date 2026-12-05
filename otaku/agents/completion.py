"""An agent's completion about the story (`AgentStoryCompletion`) — a
supervisor's review, the illustrator's prompt job: asked of the job's
model at its thinking level, the answer held to a schema, its usage
recorded against the story. Such an agent's job is an
`AgentStoryCompletionJob`; how much of the story it reads,
`AgentContextMode`, each agent building its request its own way — its
prompt cut at the split marks where the messages go (`split_prompt`),
composed as a turn composes them (`compose_messages`).

A completion gives way to the reader (`cancel`) at each piece of the
answer, never before the first: an engine reading a prompt does not hear
a hang-up until its batch is read. It never loads a model: a run reading
the story short on a local engine not running it skips it
(`is_unloaded`), for loading it would push the play's model out.
"""

import enum
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from otaku import templating
from otaku.agents.base.job import AgentJob
from otaku.context.assembler import wire_text
from otaku.context.prompt import (
    AssembledPrompt,
    JoinType,
    PromptPiece,
    PromptPieceMetadata,
    Provenance,
    WireTurn,
)
from otaku.context.tools import ToolSet
from otaku.providers import (
    Locality,
    ModelState,
    OpenAIClient,
    Stats,
    Text,
    reasoning,
)
from otaku.store import Store
from otaku.store.schema import Message

# What a completion that thinks may spend before its answer, on top of it.
_THINKING_TOKENS = 2_048

# Null-object cancel: a caller passes a real Event or nothing.
_NEVER_CANCELLED = threading.Event()


class AgentContextMode(enum.Enum):
    """How much of the story an agent's completion reads, decided for each
    job (`backend.story.agents`): the whole story as the play sent it
    (FULL), or a short read, each agent's own — the supervisor's the
    messages since its state and a few before them, the illustrator's the
    last few messages (SHORT)."""

    FULL = "full"
    SHORT = "short"


@dataclass(frozen=True, kw_only=True)
class AgentStoryCompletionJob(AgentJob):
    """The base of an agent's job that is a story completion: the thinking
    level the model is asked at, the story's chain up to the message it
    is about (`messages`), how much of the story it reads (`mode`) with
    the template for each way (`full_template`, `short_template`, the rules
    included in each, `templating.include`), the story's prompt to go on
    from reading the whole of it (`past_prompt`), the names the story
    knows (`known_names`), its premise — the story's own text, which a
    short read goes with — and the context the completion must fit (None
    while unknown)."""

    thinking_level: str | None
    messages: Sequence[Message]
    mode: AgentContextMode
    full_template: str
    short_template: str
    past_prompt: AssembledPrompt | None
    known_names: tuple[str, ...] = ()
    premise: str = ""
    context_in_force: int | None


class AgentStoryCompletion:
    """One completion about a story for the agent named `owner`, on the
    job's model at its thinking level, with room for an answer of
    `answer_tokens` (the thinking before it on top where it thinks): the
    request the agent built, asked (`ask`)."""

    def __init__(
        self,
        store: Store,
        client: OpenAIClient,
        job: AgentStoryCompletionJob,
        *,
        owner: str,
        answer_tokens: int,
        cancel: threading.Event | None = None,
    ) -> None:
        self._store = store
        self._client = client
        self._job = job
        self._owner = owner
        self._answer_tokens = answer_tokens
        self._cancel = cancel or _NEVER_CANCELLED

    def ask(
        self, request: Sequence[WireTurn], schema: Mapping[str, object], mode: AgentContextMode
    ) -> str | None:
        """The answer to `request`, held to `schema`, accumulated silently;
        filed, with its usage recorded against the story, under the owner
        and the way it read the story ("supervisor-full"). None where it
        gave way — at a piece of the answer, never in the wait for the
        first — and then nothing is recorded."""
        job = self._job
        purpose = f"{self._owner}-{mode.value}"
        stream = self._client.completion.chat(
            job.model,
            request,
            {"temperature": 0, "max_tokens": self.max_tokens},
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

    @property
    def max_tokens(self) -> int:
        """What the completion may write: its answer, and the thinking before
        it where it thinks — at a rung, the switch's on, a budget above 0;
        not off, and not at no level, which sends nothing."""
        level = self._job.thinking_level
        if level in (None, "none", "off") or reasoning.budget_of(level) == 0:
            return self._answer_tokens
        return self._answer_tokens + _THINKING_TOKENS

    def is_unloaded(self) -> bool:
        """Whether the model asked is a local engine's that it is not
        running, nor could run without loading it."""
        client, model = self._client, self._job.model
        if client.locality_of(model) is not Locality.LOCAL or not client.models.can_manage:
            return False
        found = client.models.get(model)
        return found is not None and found.state in (ModelState.UNLOADED, ModelState.LOADING)


def compose_messages(rows: Sequence[Message]) -> list[PromptPiece]:
    """`rows` composed as a request composes them (`assembler.wire_text`),
    every tool call left out and a tool's result with it: the story, not
    how a tool was asked. A card's row is left out too: its body is the
    line that brought the card in, and its character is in the cast; and
    so is a `/draw` line, which no model reads."""
    return [
        PromptPiece(
            role=row.role,
            text=wire_text(row, ToolSet(), ""),
            metadata=PromptPieceMetadata(Provenance.MESSAGE, message_id=row.id),
        )
        for row in rows
        if row.kind not in ("card", "draw", "tool")
    ]


def split_prompt(
    template: str, values: Mapping[str, object], *, owner: str, **messages: Sequence[PromptPiece]
) -> list[PromptPiece]:
    """The prompt `template` as pieces, cut at its split marks
    (`templating.split`): each text between them injected as the reader's,
    filed as `owner`'s, and at each split mark the pieces of the messages
    it names (`messages`, read by the template's tests too), as turns of
    their own."""
    out: list[PromptPiece] = []
    before = ""  # the prompt's text before a split mark
    for part in templating.split(template, **values, **messages):
        if isinstance(part, str):
            if part.strip():
                metadata = PromptPieceMetadata(Provenance.INJECTION, injection_owner=owner)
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
