"""A character card into a story, through the library: a card FILE's bytes
go into the library first (`library.cards.services` — a file it holds
already makes nothing) and the library card is brought in — or, asked to
(`story_only`), the file's card into the story alone, its character
linked to no card; a library card is brought in as it stands (an invite).
Read and vetted for the story, nothing stored (`check_card`), then
brought in (`import_card`), or
several at a story's start (`bring_in_cards`): per card the typed /card
row, the story's character — a COPY of the card's profile as its own,
linked to the library card — and the greeting turn; NO model call.

The `/card` line lands as a `kind='card'` user turn, stored AS TYPED like
every direction — the wire composes the card block from the profile at
request time, found through the row's speaker link, so a lore correction
to the TOML reaches every future request. Asked to, the row carries the
card's portrait, its first picture, by the file's name. The greeting
lands as an AUTHORED assistant turn, speaker set, provider `card` and the
card file's name for a model — the source, spelled the way generated
rows spell theirs: the card introduces the character and the character
answers, so the model continues the voice."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace

from otaku.backend.app.core.services import App
from otaku.backend.app.pictures.services import save
from otaku.backend.errors import NO_SUCH_STORY, Conflict, HeadMoved, Invalid, NotFound
from otaku.backend.library.cards import services as library_cards
from otaku.backend.story import chain
from otaku.backend.story.settings.services import settings_of
from otaku.context.cards import CARD_PROVIDER, CharacterProfile, bind, card_to_wire
from otaku.context.prompt import estimate_tokens
from otaku.store.files import FileType
from otaku.store.pictures import Attachment
from otaku.store.schema import Card, Message
from otaku.store.story import StoryMode

# A card block above roughly this many tokens gets a warning: it rides
# every request verbatim and never leaves the context, so on a small
# local window it crowds out the story itself.
_LARGE_CARD_TOKENS = 4000


@dataclass(frozen=True)
class CheckedCard:
    """A card read and vetted for a story: the profile it would be brought
    in with, what reading it noted, the composed block's cost estimate and
    whether it is worth warning about, the persona the story remembers
    ("" for none), whether a portrait could ride its row, and — for a
    file — the thumbnail of the picture it carries (None for none), the
    library card it is already (None for none) and the library cards alike,
    of the same name or picture."""

    profile: CharacterProfile
    notes: tuple[str, ...]
    block_tokens: int
    large: bool
    persona: str
    has_picture: bool
    thumbnail: bytes | None
    same_card: Card | None
    similar_cards: tuple[Card, ...]


@dataclass(frozen=True)
class BroughtIn:
    """A card brought into a story: the recorded /card row, its
    greeting turn (None where the card has none or another card greets),
    the story's character and the library card it is linked to (None for a
    card the story alone holds)."""

    line: Message
    greeting: Message | None
    character_id: int
    card_id: int | None


@dataclass(frozen=True)
class _IncomingCard:
    """A card on its way into a story, as its character is made from it:
    the card's own profile, the library card it is linked to (None for a
    card the story alone holds), the card's name and aliases, and its
    portrait (None for none)."""

    profile: CharacterProfile
    card_id: int | None
    name: str
    aliases: tuple[str, ...]
    portrait: Attachment | None


def check_card(
    app: App,
    story_id: int,
    *,
    data: bytes | None = None,
    file_name: str = "",
    card_id: int | None = None,
    name: str | None = None,
) -> CheckedCard:
    """The card a file holds — or the library card `card_id` — vetted for the
    story and nothing stored, under `name` where one is asked, else its
    own. Raises Refused — not a card, no such library card, a name asked
    that is blank, a cast name already taken, the card in the story
    already."""
    thumbnail: bytes | None = None
    if data is not None:
        checked = library_cards.check_card_file(app, data, file_name)
        same = checked.same_card
        profile = library_cards.card_profile(same) if same is not None else checked.profile
        notes, has_picture, similar = checked.notes, checked.has_picture, checked.similar_cards
        thumbnail = checked.thumbnail
    elif card_id is not None:
        same = library_cards.get_card(app, card_id)
        profile, notes, has_picture, similar = (
            library_cards.card_profile(same),
            (),
            bool(same.portraits),
            (),
        )
    else:
        raise Invalid("A card is brought in from a file or from Characters.")
    _ensure_written(profile, has_picture=has_picture)
    if name is not None:
        profile = replace(profile, name=_character_name(name))
    _ensure_free(app, story_id, profile.name, same)
    remembered = _remembered_persona(app, story_id)
    tokens = _block_tokens(app, profile, remembered)
    return CheckedCard(
        profile=profile,
        notes=tuple(notes),
        block_tokens=tokens,
        large=tokens > _LARGE_CARD_TOKENS,
        persona=remembered,
        has_picture=has_picture or (same is not None and bool(same.portraits)),
        thumbnail=thumbnail,
        same_card=same,
        similar_cards=similar,
    )


def import_card(
    app: App,
    story_id: int,
    *,
    prepared: library_cards.PreparedCardFile | None = None,
    card_id: int | None = None,
    name: str,
    reuse: int | None = None,
    tagline: str = "",
    persona: str,
    with_pictures: bool = False,
    story_only: bool = False,
    line: str = "",
    expected_head: int | None,
) -> tuple[BroughtIn, str]:
    """A card brought into the story, played on from `expected_head`, the
    head the caller read (HeadMoved where the head stands elsewhere,
    nothing written — the library included): a card FILE, read and its
    pictures passed through the intake beforehand
    (`library.prepare_card_file`, off the app's thread where the caller is),
    goes into the library first, under its own name whatever `name` says
    (`reuse` the library card the reader says it is, `tagline` a card made
    there's), a library card `card_id` as it stands; `name` is the story's
    character's alone. With
    `story_only`, a file the library holds not — nor `reuse` names — goes
    into the story alone: nothing written to the library, its character
    linked to no card, its portrait a picture of the story's. Then the
    typed row (speaker-linked to the new cast row, carrying the card's
    portrait where `with_pictures` asks and it has one), the character
    with a copy of the card's profile, linked to the library card, and the
    greeting turn — answered with the one-line report. `/undo` takes the
    exchange whole — the unplayed character with it; the library card
    stays. `line` is what the story RECORDS; the default names the file,
    or the library card."""
    _check_head(app, story_id, expected_head)
    if prepared is not None:
        data, file_name = prepared.data, prepared.file_name
        checked = library_cards.check_card_file(app, data, file_name)
        target = checked.same_card or (
            library_cards.get_card(app, reuse) if reuse is not None else None
        )
        name = _character_name(name)
        own = target.name if target is not None else checked.profile.name
        if target is not None:
            _ensure_written(library_cards.card_profile(target), has_picture=bool(target.portraits))
        else:
            _ensure_written(checked.profile, has_picture=checked.has_picture)
        _ensure_free(app, story_id, name, target)
        default_line = f"/card {file_name}" + (f" {name}" if name != own else "")
        if story_only and target is None:
            incoming = _incoming_story_only(app, story_id, checked.profile, prepared, with_pictures)
            notes = [*map(_fragment, checked.notes), "kept in this story only"]
        else:
            # The library keeps the card as it came: another name is this story's.
            card_id, made, _ = library_cards.store_card_file(
                app, prepared, reuse=reuse, tagline=tagline
            )
            incoming = _incoming_from_library(library_cards.get_card(app, card_id))
            notes = [
                *map(_fragment, checked.notes),
                "added to Characters" if made else "the card in Characters",
            ]
    elif card_id is not None:
        target = library_cards.get_card(app, card_id)
        name = _character_name(name)
        _ensure_written(library_cards.card_profile(target), has_picture=bool(target.portraits))
        _ensure_free(app, story_id, name, target)
        incoming = _incoming_from_library(target)
        notes, default_line = [], f"/card {name}"
    else:
        raise Invalid("A card is brought in from a file or from Characters.")
    mode = settings_of(app, story_id).layout.mode
    brought, profile = _bring_in(
        app,
        story_id,
        incoming,
        name=name,
        persona=persona,
        with_pictures=with_pictures,
        line=line or default_line,
        mode=mode,
        after=expected_head,
    )
    # not an undo or a regenerate: no revert is left to take
    chain.forget_discards(app, story_id)
    greeting = _greet(
        app, story_id, brought.character_id, profile, persona, mode, after=brought.line.id
    )
    tokens = _block_tokens(app, profile, persona)
    verb = "imported" if prepared is not None else "invited"
    report = [f"{verb} {name} (card ≈ {tokens} tokens)", *notes]
    if tokens > _LARGE_CARD_TOKENS:
        report.append("a large card — it rides every request and never leaves the context")
    return replace(brought, greeting=greeting), " · ".join(report)


def check_cards(app: App, card_ids: Sequence[int]) -> tuple[Card, ...]:
    """The library cards a story is started with, in pick order — refused
    for a card the library does not hold, one picked twice, one with
    neither text nor a picture (`_is_playable`), and two of one name, which
    one story's cast cannot hold."""
    if len(set(card_ids)) != len(card_ids):
        raise Invalid("A card is picked twice.")
    picked = tuple(library_cards.get_card(app, card_id) for card_id in card_ids)
    seen: set[str] = set()
    for card in picked:
        if not _is_playable(library_cards.card_profile(card), has_picture=bool(card.portraits)):
            raise Conflict(f"{card.name} card is empty, cannot start a story with it.")
        if card.name.casefold() in seen:
            raise Conflict(f"Two of the cards are called {card.name} — rename one first.")
        seen.add(card.name.casefold())
    return picked


def bring_in_cards(
    app: App,
    story_id: int,
    cards: Sequence[Card],
    *,
    card_pictures: Collection[int],
    persona: str,
) -> list[BroughtIn]:
    """Library cards brought into a story just made, in pick order: a card
    row and a character each — the row carrying the card's portrait for
    a card in `card_pictures` — then the greeting of the first card that has
    one: one greeting, so the story opens on one voice."""
    mode = settings_of(app, story_id).layout.mode
    after: int | None = None
    brought: list[BroughtIn] = []
    greeter: tuple[int, CharacterProfile] | None = None
    for card in cards:
        one, profile = _bring_in(
            app,
            story_id,
            _incoming_from_library(card),
            name=card.name,
            persona=persona,
            with_pictures=card.id in card_pictures,
            line=f"/card {card.name}",
            mode=mode,
            after=after,
        )
        brought.append(one)
        after = one.line.id
        if greeter is None and profile.greeting:
            greeter = (len(brought) - 1, profile)
    if greeter is not None and after is not None:
        index, profile = greeter
        greeting = _greet(
            app, story_id, brought[index].character_id, profile, persona, mode, after=after
        )
        brought[index] = replace(brought[index], greeting=greeting)
    return brought


def _bring_in(
    app: App,
    story_id: int,
    incoming: _IncomingCard,
    *,
    name: str,
    persona: str,
    with_pictures: bool,
    line: str,
    mode: StoryMode,
    after: int | None,
) -> tuple[BroughtIn, CharacterProfile]:
    """One card's row and character: the typed row (its portrait on it
    where asked and the card has one), the character — the card's
    profile under `name` as its copy, the card's name and aliases its
    aliases, linked to the library card where there is one — and the row's
    speaker link. Answered with the profile as the story holds it, which
    its greeting speaks from."""
    profile = replace(incoming.profile, name=name, user=persona)
    row = chain.append_message(
        app,
        story_id,
        Message(
            role="user",
            body=line,
            kind="card",
            mode=mode,
            attachments=(incoming.portrait,) if with_pictures and incoming.portrait else (),
        ),
        after=after,
    )
    aliases = tuple(
        alias
        for alias in dict.fromkeys([incoming.name, *incoming.aliases])
        if alias.casefold() != name.casefold()
    )
    # Made by the card, no model — the file it came from is in its profile.
    character_id = app._store.characters.add(
        story_id,
        name,
        aliases=aliases,
        profile=profile.to_toml(),
        provider=CARD_PROVIDER,
        card_id=incoming.card_id,
    )
    # The speaker link is the compose key: the row was recorded before
    # the cast row could exist, so the attribution follows it.
    app._store.messages.set_speaker(row.id, character_id, name)
    recorded = replace(row, speaker=name, speaker_id=character_id)
    return BroughtIn(recorded, None, character_id, incoming.card_id), profile


def _incoming_from_library(card: Card) -> _IncomingCard:
    """A library card on its way into a story, linked to it."""
    return _IncomingCard(
        library_cards.card_profile(card),
        card.id,
        card.name,
        card.aliases,
        # the portrait rides the card's row as a turn's picture does
        Attachment.of(card.portraits[0]) if card.portraits else None,
    )


def _incoming_story_only(
    app: App,
    story_id: int,
    profile: CharacterProfile,
    prepared: library_cards.PreparedCardFile,
    with_pictures: bool,
) -> _IncomingCard:
    """A card file's card on its way into a story that alone will hold
    it: its profile, no library card, and its picture — stored as the
    story's, where its row is to carry it — its portrait."""
    portrait = None
    if with_pictures and prepared.main is not None:
        portrait = save(app._store.files, FileType.STORY, prepared.main, story_id, Attachment)
    return _IncomingCard(profile, None, profile.name, (), portrait)


def _greet(
    app: App,
    story_id: int,
    character_id: int,
    profile: CharacterProfile,
    persona: str,
    mode: StoryMode,
    *,
    after: int,
) -> Message | None:
    """The profile's greeting as the character's own turn, after `after`;
    None for a card without one."""
    greeting = bind(profile.greeting, char=profile.name, user=persona)
    if not greeting:
        return None
    return chain.append_message(
        app,
        story_id,
        Message(
            role="assistant",
            body=greeting,
            kind="dialogue",
            speaker=profile.name,
            speaker_id=character_id,
            # The source, spelled the way generated rows spell theirs:
            # no model wrote this — the card's file did.
            provider=CARD_PROVIDER,
            model=profile.file_name or None,
            mode=mode,
        ),
        after=after,
    )


def _fragment(sentence: str) -> str:
    """A note's sentence as the report's lowercase line carries it: its
    first letter down, its full stop off."""
    return sentence[:1].lower() + sentence[1:].removesuffix(".")


def _check_head(app: App, story_id: int, expected_head: int | None) -> None:
    """The story there, its head where the caller saw it — checked before
    the library is written, so a refusal leaves both as they were."""
    if not app._store.stories.exists(story_id):
        raise NotFound(NO_SUCH_STORY)
    head = app._store.stories.get_head(story_id)
    if head != expected_head:
        raise HeadMoved(head)


def _character_name(name: str) -> str:
    """The name a story's character is brought in under, trimmed;
    refused where it is blank."""
    cleaned = name.strip()
    if not cleaned:
        raise Invalid("A character needs a name.")
    return cleaned


def _ensure_written(profile: CharacterProfile, *, has_picture: bool) -> None:
    """Refused where the card gives a story nothing but its name
    (`_is_playable`)."""
    if not _is_playable(profile, has_picture=has_picture):
        raise Conflict(f"{profile.name} has no text yet.")


def _is_playable(profile: CharacterProfile, *, has_picture: bool) -> bool:
    """Whether a card gives a story more than its name: text
    (`library_cards.is_blank` says it has none yet), or a picture — a name
    and a picture are enough."""
    return has_picture or not library_cards.is_blank(profile)


def _ensure_free(app: App, story_id: int, name: str, card: Card | None) -> None:
    """Refused where the story's cast already answers to the name —
    bringing the card in over it would double the character — or already
    holds the library card, under another name."""
    existing = app._store.characters.find(story_id, name)
    if existing is not None:
        source = "imported earlier" if existing.profile else "extracted from play"
        raise Conflict(
            f"{existing.name} already exists in this story ({source}) — "
            f"import under another name: /card FILE NAME."
        )
    if card is not None:
        linked = next(
            (c for c in app._store.characters.list(story_id) if c.card_id == card.id), None
        )
        if linked is not None:
            raise Conflict(f"{card.name} is in this story already, as {linked.name}.")


def _block_tokens(app: App, profile: CharacterProfile, persona: str) -> int:
    """The composed block's cost estimate, over the persona the ask
    defaults to — the answer only swaps a name, never the size class."""
    return estimate_tokens(
        card_to_wire(
            replace(profile, user=persona or "you").to_toml(),
            app._prompts().card_framing,
            app._prompts().card_empty_framing,
            char=profile.name,
        )
    )


def _remembered_persona(app: App, story_id: int | None) -> str:
    """A story's memory of who the player is: the `user` binding in the
    latest imported card's profile — so a story asks once and later
    imports default to the same name, with no setting anywhere. "" when
    none, or no story — the frontend asks with its own default then."""
    if story_id is None:
        return ""
    for character in reversed(app._store.characters.list(story_id)):
        profile = library_cards.story_profile(character)
        if profile is not None and profile.user:
            return profile.user
    return ""
