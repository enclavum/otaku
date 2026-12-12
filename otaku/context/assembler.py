"""The prompt assembler — composes what the model sees each turn.

`docs/context_design.md` is the spec, and this module is shaped after
its cases so the two read side by side:

- cases 1-2 (a short story; no summaries): everything verbatim —
  `_Assembly._split` finds no middle to replace;
- case 3 (scenes cover the middle): HEAD verbatim, the covered scenes
  as their summaries in one recap, the TAIL verbatim and scene-aligned
  — `_split` again, the recap laid out by `_Assembly._degrade`
  (its first level);
- case 4 (the context outgrows the limit): the oldest summaries drop
  and the story-so-far THROUGH the last replaced scene stands in for
  them — `_degrade`;
- case 5 (degrading summaries is not enough): the tail target steps
  down `_TAIL_STEP` at a time to the `_TAIL_FLOOR`, the context rebuilt
  at each rung — the ladder loop in `assemble_story`;
- case 6 (nothing left to degrade): the assembly refuses —
  `ContextOverflowError`, the sentence to show riding it.

The limit is the context in force — the model's window, under the
context limit where one is set (`context_in_force`) — minus a reserve for the model's
reply — sized
from the story's own recent replies, so a terse story reserves little
and a florid one enough. Card rows and pinned rows are never
summarized and never dropped: in a replaced scene a card rides whole in
front of its scene's summary, and a pinned row after it, quoted under
`pinned_header` inside the recap — each in story order, around the
history once its scene is rolled into it.

The shape is deliberately story-like, because injected structure breaks
a roleplay model's prose: the system message is the user's own text,
untouched; the recap is prose and nothing else — journals stay in the
store, never in the prompt. The assembler collects the request's text
as pieces in order, each with where it comes from (`PromptPiece`): the
premise, a stored row, the recap's header, history and scene summaries,
an injection — so a preview shows each for what it is, and nothing is
hand-glued. Each wire concatenates them as it sends them. The chat
wire's unit is the exchange: consecutive same-role pieces (a `/me`
direction beside its line, the recap beside the tail) merge into one
turn, blank-line separated, so the wire alternates the way a chat API
expects (`AssembledPrompt.as_chat`); the text wire joins them into one
text. Roles are fixed as stored — nothing relabels them. The wire
promise: the code adds NOTHING but the recap and the injections it was
handed — bodies go out exactly as stored, composed per turn by
`syntax.to_wire`.

Injections are `context.injections`' — what one is, how a story's
settings become some, where each goes. This module decides WHEN: the
system ones join the system message before the budget is cut, the
numbered ones are placed once the recap's level is settled, and both
cost their tokens in the fit. What the assembly builds — the request
in pieces, and how each wire sends it — is `context.prompt`'s.
"""

from bisect import bisect_left
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from otaku.context import syntax, tools
from otaku.context.cards import CARD_PROVIDER, card_to_wire
from otaku.context.injections import Injection, inject_into_tail, system_injections
from otaku.context.prompt import (
    IMAGE_TOKENS_ESTIMATE,
    AssembledPrompt,
    JoinType,
    PromptPiece,
    PromptPieceMetadata,
    Provenance,
    WirePicture,
    estimate_tokens,
)
from otaku.providers import PicturesRide
from otaku.store import Store
from otaku.store.files import FileStore
from otaku.store.schema import Message, Scene
from otaku.store.story import StoryMode
from otaku.templating import render

_DEFAULT_CONTEXT = 8_192  # when the provider states no max context
# The reply reserve is sized from the story itself: the longest of the
# last _RESERVE_SAMPLE assistant replies, _RESERVE_HEADROOM on top.
_RESERVE_SAMPLE = 5
_RESERVE_HEADROOM = 1.2
_RESERVE_FALLBACK = 1_024  # before any reply exists to measure
# Case 5's ladder: the tail target steps down by _TAIL_STEP per rung and
# never below _TAIL_FLOOR — below that a roleplay tail loses the voice.
_TAIL_STEP = 50
_TAIL_FLOOR = 50


class ContextOverflowError(Exception):
    """Case 6: the story cannot fit the limit even fully degraded. The
    message is the sentence to show; the figures that did not meet ride
    with it — `tokens` the smallest the story gets, `limit` what it had
    to fit (the context less the reply's reserve), `context_in_force`
    what the request was cut to."""

    def __init__(self, message: str, *, tokens: int, limit: int, context_in_force: int) -> None:
        super().__init__(message)
        self.tokens = tokens
        self.limit = limit
        self.context_in_force = context_in_force


class PromptTexts(Protocol):
    """What this module reads of the prompts object by name. The
    settings' `Prompts` satisfies it structurally — this package may
    not import `settings`."""

    @property
    def recap_header(self) -> str: ...
    @property
    def card_framing(self) -> str: ...  # the card block template, for composing card rows
    @property
    def card_empty_framing(self) -> str: ...  # a card's block where none of its fields came up
    @property
    def pinned_header(self) -> str: ...  # opens the pinned rows the recap quotes
    @property
    def story_framing(self) -> str: ...  # the text wire's instruction around the premise
    @property
    def tool_framing(self) -> str: ...  # a tool turn's text as the model reads it


@dataclass(frozen=True)
class ContextShape:
    """The window an assembly is cut to. All required: the values come
    from the config and the model — defaults here would be a second
    copy of theirs."""

    head_messages: int
    min_tail_messages: int  # the tail never targets fewer; case 5 lowers it in emergencies
    # What a request is cut to (`context_in_force`).
    context_in_force: int


def assemble_story(
    store: Store,
    story_id: int | None,
    *,
    system: str,
    messages: list[Message],
    injections: Sequence[Injection],
    tool_set: tools.ToolSet,
    prompts: PromptTexts,
    shape: ContextShape,
    pictures_ride: PicturesRide = PicturesRide.NONE,
) -> AssembledPrompt:
    """The next request — the one door of the turn, the preview and the
    warm-up. What the caller holds is handed in (a story may not exist
    yet), the injections built; the scenes, the card profiles and the
    pictures are read from the store. A `/draw` line is never read by a
    model: it is left out before anything is counted.
    Raises `ContextOverflowError` (case 6) when even the case-5 floor
    cannot fit."""
    messages = [m for m in messages if m.kind != "draw"]
    scenes: list[Scene] = []
    if story_id is not None and messages:
        scenes = store.scenes.get_current(story_id, [m.id for m in messages])
    assembly = _Assembly(
        premise=system,
        messages=_composed_cards(store, story_id, messages, prompts),
        scenes=scenes,
        injections=injections,
        tool_set=tool_set,
        recap_header=prompts.recap_header,
        pinned_header=prompts.pinned_header,
        story_framing=prompts.story_framing,
        tool_framing=prompts.tool_framing,
        shape=shape,
        files=store.files,
        pictures_ride=pictures_ride,
    )
    limit = max(0, shape.context_in_force - assembly.reserve)

    for tail_target in assembly.rungs:  # case 5
        prompt = assembly.compose(tail_target, limit)
        if prompt.total_tokens <= limit:
            return prompt
    # Case 6: nothing left to degrade — refuse with directions, and the
    # two figures that did not meet: the smallest the story gets, and
    # the context it had to fit.
    raise ContextOverflowError(
        f"The story does not fit the context limit: it needs {prompt.total_tokens:,} tokens even "
        f"fully summarized and with the tail reduced, and the context is "
        f"{shape.context_in_force:,} tokens — "
        f"raise it or run /extract to close more scenes.",
        tokens=prompt.total_tokens,
        limit=limit,
        context_in_force=shape.context_in_force,
    )


def summarized_scenes(
    message_ids: Sequence[int],
    scenes: Sequence[Scene],
    *,
    head_messages: int,
    tail_target: int,
) -> list[Scene]:
    """The scenes a request over the rows `message_ids` summarizes rather
    than sends verbatim: each with a summary ending past the head and
    strictly BEFORE the tail, whose first row sits `tail_target`-plus-one
    from the end. Decided by count alone, never by tokens, so a row not
    stored yet counts whatever its length; none while the rows fit head
    and tail."""
    count = len(message_ids)
    if count <= head_messages + tail_target:
        return []
    position = {message_id: at for at, message_id in enumerate(message_ids)}
    tail_start = count - tail_target - 1
    return [
        scene
        for scene in scenes
        if scene.summary and head_messages - 1 < position.get(scene.end_message_id, -1) < tail_start
    ]


def get_join_type(previous: Message | None, next: Message) -> JoinType:
    """How `next` joins `previous`, the row before it — the wire's and
    the canvas's one rule, read off the two rows and the newlines at the
    boundary: INLINE where both were written in story mode, neither
    stands alone (a card's line or greeting, a chapter), and no newline
    stands at the end of the one or the start of the other; PARAGRAPH
    otherwise — the first row, a chat row or a row standing alone on
    either side, a break the reader typed or the model wrote at the
    edge. Spaces at the edges decide nothing. A tool's result runs on in
    story mode like any row written there: story mode does not draw it,
    so the reply after it goes on in the paragraph the call interrupted."""
    if previous is None:
        return JoinType.PARAGRAPH
    rows = (previous, next)
    if any(row.mode is not StoryMode.STORY for row in rows):
        return JoinType.PARAGRAPH
    # A card's line and greeting stand alone in any mode: nobody wrote
    # them into the text. So does a chapter, a heading over the text, and
    # a /draw line, which is no text of the story's.
    if any(
        row.kind in ("card", "chapter", "draw") or row.provider == CARD_PROVIDER for row in rows
    ):
        return JoinType.PARAGRAPH
    if previous.body.rstrip(" \t").endswith("\n") or next.body.lstrip(" \t").startswith("\n"):
        return JoinType.PARAGRAPH
    return JoinType.INLINE


def wire_text(
    message: Message, tool_set: tools.ToolSet, tool_framing: str, *, is_last: bool = False
) -> str:
    """One stored row's wire text, as a request sends it, composed per turn
    (card rows included: their bodies arrive composed, and `to_wire`'s card
    branch returns them untouched — card prose that happens to spell an
    inliner is never split as syntax), its tool calls first put as
    `tool_set` has them (`tools.to_wire`)."""
    body = tools.to_wire(message.body, tool_set)
    if message.role == "tool":
        # A tool's result — a tool turn: not a typed line, and read out of
        # character, the tool named as the model named it in the call — the
        # row's `provider`.
        return render(tool_framing, tool=message.provider or "tool", body=body)
    if message.role == "assistant":
        # The model's row is not a typed line — no direction to read off
        # it — and goes as it stands.
        return body
    return syntax.to_wire(replace(message, body=body), is_last=is_last)


def context_in_force(context_window: int | None, context_limit: int) -> int:
    """The context a prompt is cut to: the model's window (or the
    default where nobody states one), or the context limit where it is
    lower — 0 for no limit. The one rule, so the turn, the preview and
    the warm-up cut alike."""
    window = context_window or _DEFAULT_CONTEXT
    return min(window, context_limit) if context_limit else window


# ---------- the cases ----------


@dataclass
class _CoveredScene:
    """One scene covering part of the middle, as the recap tells it:
    its id, its number and title (the dossier's), its summary, the story-so-far
    rollup THROUGH it (its rung of the ladder), and the rows its span held
    that ride whole — its cards, to go in front of the summary, and its
    pinned rows, after it, each in story order — paired so case 4 can
    replace a summary without losing what must float."""

    scene_id: int
    scene_num: int
    scene_title: str
    cards: list[Message]
    pinned: list[Message]
    summary: str
    history: str


@dataclass(frozen=True)
class _RecapLevel:
    """One of case 4's levels: the recap — its own pieces, and the rows
    riding it whole — what it costs, and how many scenes its history
    covers."""

    rows: list[Message | PromptPiece]
    tokens: int  # the rows as one text, estimated
    rolled_up: int  # scenes the history covers instead


@dataclass(frozen=True)
class _Assembly:
    """What every rung of the ladder composes from — gathered once, the
    store read, and fixed from there."""

    premise: str
    messages: list[Message]  # card rows composed
    scenes: Sequence[Scene]
    injections: Sequence[Injection]
    tool_set: tools.ToolSet  # how a row's tool calls go on the wire
    recap_header: str
    pinned_header: str  # opens the pinned rows the recap quotes
    story_framing: str  # the text wire's instruction, `{{premise}}` to fill
    tool_framing: str  # a tool turn's enclosure, `{{tool}}` and `{{body}}` to fill
    shape: ContextShape
    files: FileStore  # where a row's pictures are read from
    pictures_ride: PicturesRide

    @property
    def reserve(self) -> int:
        """Room left for the model's reply: the longest of the story's last
        `_RESERVE_SAMPLE` assistant replies, `_RESERVE_HEADROOM` on top — a
        terse story reserves little, a florid one enough. Before any reply
        exists to measure, `_RESERVE_FALLBACK` stands in."""
        replies = [m for m in self.messages if m.role == "assistant"][-_RESERVE_SAMPLE:]
        if not replies:
            return _RESERVE_FALLBACK
        return int(max(estimate_tokens(m.body) for m in replies) * _RESERVE_HEADROOM)

    @property
    def rungs(self) -> list[int]:
        """Case 5's rungs: the configured tail target first, then
        `_TAIL_STEP` fewer per rung, stopping at the `_TAIL_FLOOR`. The
        reduction never persists — the setting is the caller's."""
        rungs = [self.shape.min_tail_messages]
        while rungs[-1] > _TAIL_FLOOR:
            rungs.append(max(_TAIL_FLOOR, rungs[-1] - _TAIL_STEP))
        return rungs

    def compose(self, tail_target: int, limit: int) -> AssembledPrompt:
        """One rung of the ladder: the context by cases 1-3, then case 4's
        degrade levels until one fits the budget — the limit less the
        system message. Returns the deepest level when none does — the
        ladder reads the size and steps down."""
        system = self._system_pieces()
        joined = "\n\n".join(piece.text for piece in system)  # `AssembledPrompt.system`
        budget = max(0, limit - (estimate_tokens(joined) if joined else 0))
        head, covered, tail = self._split(tail_target)
        verbatim = head + tail
        # A card's or a pinned row in a covered scene rides the recap
        # whole, at every level, and its pictures with it: a card's
        # portrait outlives the summary of the scene it came in.
        riding = {m for scene in covered for m in (*scene.cards, *scene.pinned)}
        whole = [m for m in self.messages if m in riding]  # in story order, for the pictures
        pictures_of, pictures_held = self._pictures(head + whole + tail)
        # The recap's estimate holds their text; their pictures are added here.
        whole_pictures_tokens = IMAGE_TOKENS_ESTIMATE * sum(
            len(pictures_of.get(m, ())) for m in whole
        )
        head_tokens = sum(self._wire_tokens(m, pictures_of.get(m, ())) for m in head)
        tail_tokens = sum(
            self._wire_tokens(m, pictures_of.get(m, ()), is_last=i == len(tail) - 1)
            for i, m in enumerate(tail)
        )
        # What the numbered injections cost; the system ones are the system message's.
        injected_tokens = sum(
            estimate_tokens(i.text)
            for i in self.injections
            if i.position.depth is not None and i.text
        )

        # The doc's case 4 drops summaries until the context fits and only
        # then swaps the history in; here every candidate level carries its
        # history INSIDE the fit test, and one more scene is absorbed when a
        # level still does not fit. A deliberate divergence: the doc conveys
        # the big picture, resting on the shared assumption that a history
        # is about one summary long — this loop is what that picture means
        # once every size is actually measured. Level 0 is always yielded.
        for recap in self._degrade(covered, pictures_of):
            if (
                head_tokens + recap.tokens + whole_pictures_tokens + tail_tokens + injected_tokens
                <= budget
            ):
                break  # the first fit wins; the deepest level rides otherwise

        # The recap is a wall: an injection stays in the tail under it.
        wall = len(head) + len(recap.rows) if recap.rows else 0
        rows = inject_into_tail([*head, *recap.rows, *tail], self.injections, wall)
        # A picture is counted only where its row is sent whole — verbatim,
        # or riding the recap whole: a summarized row's is neither sent
        # nor missed, the summary is what remains of the turn. Omitted is
        # what would not load — no vision, a file gone.
        pictures_attached = sum(len(m.attachments) for m in head + whole + tail)
        pictures_sent = sum(len(pictures) for pictures in pictures_of.values())
        return AssembledPrompt(
            pieces=(*system, *self._pieces(rows, pictures_of, riding)),
            story_framing=self.story_framing,
            limit=limit,
            transcript_tokens=head_tokens
            + recap.tokens
            + whole_pictures_tokens
            + tail_tokens
            + injected_tokens,
            head=len(head),
            middle=len(self.messages) - len(verbatim),
            tail=len(tail),
            tail_target=tail_target,
            scenes_rolled_up=recap.rolled_up,
            pictures_omitted=pictures_attached - pictures_sent - pictures_held,
            pictures_held=pictures_held,
        )

    def _split(self, tail_target: int) -> tuple[list[Message], list[_CoveredScene], list[Message]]:
        """Cases 1-3: HEAD + the covered scenes + TAIL. The tail is
        scene-aligned and the target is a MINIMUM: the tail starts right
        after the last summarized scene's end and never holds fewer than
        `tail_target` — a scene whose span ends exactly at the tail's
        first message is not summarized; its whole span rides verbatim and
        the tail grows past the minimum. Scenes ending inside the head or
        the tail stay verbatim there and are not summarized.

        A card's row or a pinned row in the replaced region is never
        replaced with it: it joins the first covered scene ending at or
        after it, whose summary it rides beside — a card in front of it,
        a pinned row after it.
        Cases 1-2 (short by count, or no covering scene) come out of here
        as no covered scenes — everything verbatim, the head split off all
        the same."""
        messages, head_messages = self.messages, self.shape.head_messages
        covering = summarized_scenes(
            [m.id for m in messages],
            self.scenes,
            head_messages=head_messages,
            tail_target=tail_target,
        )
        if not covering:
            return messages[:head_messages], [], messages[head_messages:]
        position = {m.id: i for i, m in enumerate(messages)}
        boundary = position[covering[-1].end_message_id]
        # numbered as the dossier numbers them: among the current scenes
        number = {s.id: n for n, s in enumerate(self.scenes, 1)}
        covered = [
            _CoveredScene(
                s.id,
                number[s.id],
                s.title,
                cards=[],
                pinned=[],
                summary=s.summary,
                history=s.history,
            )
            for s in covering
        ]
        ends = [position[s.end_message_id] for s in covering]
        for m in messages[head_messages : boundary + 1]:
            if m.kind == "card" or m.pinned:
                scene = covered[bisect_left(ends, position[m.id])]
                (scene.cards if m.kind == "card" else scene.pinned).append(m)
        return messages[:head_messages], covered, messages[boundary + 1 :]

    def _pictures(self, rows: list[Message]) -> tuple[dict[Message, tuple[WirePicture, ...]], int]:
        """Which pictures ride which row sent whole — the verbatim rows and
        the rows the recap carries whole, in story order — read from the
        folder here and only here: every row's — or, where the engine gathers
        every picture onto the latest prompt, the newest pictured row's
        alone, so a follow-up without a picture still reaches the model
        with the picture it is about, and no second row's stacks under
        it — and how many the earlier rows were held back that way. A
        file that is gone is skipped; a model that cannot see reads none.
        A row is its own key: a stored row's id tells it from every other."""
        if self.pictures_ride is PicturesRide.NONE:
            return {}, 0
        pictured = [m for m in rows if m.attachments]
        held = 0
        if self.pictures_ride is PicturesRide.LATEST and pictured:
            held = sum(len(m.attachments) for m in pictured[:-1])
            pictured = pictured[-1:]
        pictures_of: dict[Message, tuple[WirePicture, ...]] = {}
        for message in pictured:
            found = (self.files.get_picture(a.file) for a in message.attachments)
            pictures = tuple(WirePicture(*f) for f in found if f is not None)
            if pictures:
                pictures_of[message] = pictures
        return pictures_of, held

    def _degrade(
        self,
        covered: list[_CoveredScene],
        pictures_of: Mapping[Message, tuple[WirePicture, ...]],
    ) -> Iterator[_RecapLevel]:
        """Case 4, one level at a time: level 0 is case 3's recap — every
        covered scene's cards in front of its summary and its pinned rows
        quoted after it (`_pinned_pieces`), oldest first. Level k replaces the
        summaries of the first k+1 scenes with the story-so-far THROUGH
        the last of them (its own history rung); their cards float in
        front of the history, and their pinned rows are quoted after it,
        together. A replaced scene without a rung falls back to the
        nearest older one — the scenes past that rung go uncovered rather
        than retold. The recap's header stands right over its first
        summary — the history, or a kept scene's — so the cards ahead of it
        stay outside the summary; with no summary left, there is none.

        Level 0 always, then each deeper level up to the history alone. No
        covered scenes yields the one empty level (cases 1-2)."""
        if not covered:
            yield _RecapLevel([], 0, 0)
            return
        for level in range(len(covered) + 1):
            replaced, kept = covered[:level], covered[level:]
            history = ""
            rolled = 0
            for index in range(len(replaced) - 1, -1, -1):
                if replaced[index].history:
                    history = replaced[index].history
                    rolled = index + 1
                    break
            rows: list[Message | PromptPiece] = []
            for scene in replaced:
                rows.extend(scene.cards)
            if history:
                rows.append(_recap_piece(history, Provenance.HISTORY))
            rows.extend(self._pinned_pieces([m for s in replaced for m in s.pinned], pictures_of))
            for scene in kept:
                rows.extend(scene.cards)
                rows.append(_recap_piece(scene.summary, Provenance.SCENE, scene))
                rows.extend(self._pinned_pieces(scene.pinned, pictures_of))
            summary = (Provenance.HISTORY, Provenance.SCENE)
            first = next(
                (
                    at
                    for at, row in enumerate(rows)
                    if isinstance(row, PromptPiece) and row.metadata.provenance in summary
                ),
                None,
            )
            if self.recap_header and first is not None:
                rows.insert(first, _recap_piece(self.recap_header, Provenance.HELPER))
            recap = "\n\n".join(self._text_of(row) for row in rows)
            yield _RecapLevel(rows, estimate_tokens(recap) if rows else 0, rolled)

    def _pinned_pieces(
        self, pinned: list[Message], pictures_of: Mapping[Message, tuple[WirePicture, ...]]
    ) -> list[PromptPiece]:
        """Pinned rows as the recap quotes them, out of their place: under
        one `pinned_header`, each one's wire text, its pictures with it —
        a user row of the recap whatever the row's own role: a quotation,
        never a turn to answer or to imitate. A row with nothing to send
        is not quoted, and no header opens nothing."""
        out = []
        for m in pinned:
            body = wire_text(m, self.tool_set, self.tool_framing).strip()
            pictures = pictures_of.get(m, ())
            if body or pictures:
                metadata = PromptPieceMetadata(Provenance.PINNED_MESSAGE)
                out.append(PromptPiece(role="user", text=body, images=pictures, metadata=metadata))
        if out and self.pinned_header:
            out.insert(0, _recap_piece(self.pinned_header, Provenance.HELPER))
        return out

    # ---- the pieces ----

    def _system_pieces(self) -> list[PromptPiece]:
        """The system message in pieces: the premise, then each injection
        that goes in it (`system_injections`) — a blank line apart,
        `AssembledPrompt.system`."""
        premise = PromptPieceMetadata(Provenance.SYSTEM)
        out = [PromptPiece(role="system", text=self.premise, metadata=premise)]
        out += [_injection_piece(i, "system") for i in system_injections(self.injections)]
        return [piece for piece in out if piece.text]

    def _pieces(
        self,
        rows: Sequence[Message | PromptPiece | Injection],
        pictures_of: Mapping[Message, tuple[WirePicture, ...]],
        riding: Collection[Message],
    ) -> list[PromptPiece]:
        """The transcript in pieces, in order: a stored row as it goes on
        the wire — its text composed, its pictures, its seam with the row
        before it (`get_join_type`), a card as a card, its id where it is
        in its own place and not `riding` the recap — the recap's own as
        they were made, a pinned row it quotes among them, and an
        injection as its own piece. A row with nothing to send — a
        reply that was only a call of a tool now off — is no piece: an
        empty turn teaches a model to answer with nothing. Nor is one
        with no words left (`_drop_blank`)."""
        # The recap's own and the injections are made with something to send.
        rows = [
            row
            for row in rows
            if not isinstance(row, Message)
            or wire_text(row, self.tool_set, self.tool_framing)
            or pictures_of.get(row)
        ]
        out: list[PromptPiece] = []
        for at, row in enumerate(rows):
            if isinstance(row, PromptPiece):
                out.append(row)
                continue
            if isinstance(row, Injection):
                out.append(_injection_piece(row, "user"))
                continue
            message_id = None if row in riding else row.id
            if row.kind == "card":
                metadata = PromptPieceMetadata(
                    Provenance.CARD_MESSAGE, message_id=message_id, card_name=row.speaker or ""
                )
            else:
                metadata = PromptPieceMetadata(Provenance.MESSAGE, message_id=message_id)
            previous = rows[at - 1] if at else None
            out.append(
                PromptPiece(
                    role=row.role,
                    # Newest = the LAST POSITION, never object identity: two
                    # rows can hold the same text, and only where a row sits
                    # decides whether its cue is still live.
                    text=wire_text(
                        row, self.tool_set, self.tool_framing, is_last=at == len(rows) - 1
                    ),
                    images=pictures_of.get(row, ()),
                    # the recap's own pieces and an injection are written in
                    # no mode of the story's: a paragraph from them
                    join_type=get_join_type(
                        previous if isinstance(previous, Message) else None, row
                    ),
                    metadata=metadata,
                )
            )
        return _drop_blank(out)

    def _text_of(self, row: Message | PromptPiece | Injection) -> str:
        """A row's wire text: a stored row's composed (`wire_text`), the
        recap's own and an injection's as they were made."""
        if isinstance(row, Message):
            return wire_text(row, self.tool_set, self.tool_framing)
        return row.text

    def _wire_tokens(
        self, message: Message, pictures: tuple[WirePicture, ...], *, is_last: bool = False
    ) -> int:
        """Tokens one row costs on the wire: its text, and `IMAGE_TOKENS_ESTIMATE` for
        each picture to send with it."""
        text = wire_text(message, self.tool_set, self.tool_framing, is_last=is_last)
        text_tokens = estimate_tokens(text)
        return text_tokens + IMAGE_TOKENS_ESTIMATE * len(pictures)


# ---------- pieces made here ----------


def _recap_piece(
    text: str, provenance: Provenance, scene: _CoveredScene | None = None
) -> PromptPiece:
    """One of the recap's own pieces — its header, the history, a scene's
    summary (`scene`, the one it summarizes), the header over the pinned
    rows it quotes — a user row of the wire, never stored."""
    if scene is None:
        metadata = PromptPieceMetadata(provenance)
    else:
        metadata = PromptPieceMetadata(
            provenance,
            scene_id=scene.scene_id,
            scene_num=scene.scene_num,
            scene_title=scene.scene_title,
        )
    return PromptPiece(role="user", text=text, metadata=metadata)


def _injection_piece(injection: Injection, role: str) -> PromptPiece:
    """An injection's piece: in the system message ("system"), or a user
    row of its own before one of the reader's messages."""
    metadata = PromptPieceMetadata(
        Provenance.INJECTION,
        injection_owner=injection.owner,
        injection_position=injection.position,
    )
    return PromptPiece(role=role, text=injection.text, metadata=metadata)


def _drop_blank(pieces: list[PromptPiece]) -> list[PromptPiece]:
    """The pieces with words or pictures to send. One with neither — a
    line that opened a paragraph with a cue alone, the cue spent — is
    left out, and the paragraph it opened passes on to the piece after
    it, as the canvas still draws it."""
    out: list[PromptPiece] = []
    opened = False  # a piece left out opened a paragraph
    for piece in pieces:
        if not piece.text.strip() and not piece.images:
            opened = opened or piece.join_type is JoinType.PARAGRAPH
            continue
        if opened:
            piece = replace(piece, join_type=JoinType.PARAGRAPH)
            opened = False
        out.append(piece)
    return out


# ---------- store reads ----------


def _composed_cards(
    store: Store, story_id: int | None, messages: list[Message], prompts: PromptTexts
) -> list[Message]:
    """The transcript with each card row's wire text composed from its
    character's profile (`cards.card_to_wire`), found through the row's
    speaker link. A row with no reachable profile — the body predates the
    typed-row shape, or the link is gone — sends its body as it stands."""
    if story_id is None or all(m.kind != "card" for m in messages):
        return messages
    carded = {c.id: c for c in store.characters.list(story_id) if c.profile}
    out: list[Message] = []
    for m in messages:
        who = carded.get(m.speaker_id) if m.kind == "card" and m.speaker_id else None
        if who is not None and who.profile:
            body = card_to_wire(
                who.profile, prompts.card_framing, prompts.card_empty_framing, char=who.name
            )
            m = replace(m, body=body)
        out.append(m)
    return out
