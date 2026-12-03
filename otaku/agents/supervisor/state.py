"""What a state holds (`store.states`): the update the supervisor
reported, and the record of the story's state it makes.

The state's one definition is `format/schema.json`, read and walked by
`schema`: its sections — every top-level object — and their keys, each
key's scope (`in`, `out`, `prompt`). A record makes the three scopes
(`scope_in`, `scope_out`, `scope_prompt`), and an update applied to it
the next record (`apply_update`): a key the record shows and the update
asks for is reported as a change, one only asked for is the update's
own (`schema.merge_by_scope`). What an update must hold is decided here, never
in the file (`_is_required`): a text shown as "[requested]" (`_is_requested`),
who joined an empty stage, and a date the days rolled past without moving
it (`_is_date_stale`). No section is named here but in special
cases, each in its own function: who is in the scene, the characters
section's keys (`in_scene`, `_add_everyone_present`), moved by the
stage's reports of those there and not (`_stage_schema`, `_move_scene`),
the conversation naming only them (`_drop_absent_names`); the trackers, whose
keys are the author's items (`_tracker_properties`) and which a record
holds only while listed (`_drop_unlisted`) — a review still shown those
it starts from (`_add_unlisted`); the days passed and the date, moved
on by the days rolled over (`_move_setting`), and what the play is told
listed as facts (`facts_of`). The author's edits of a state are laid on
its record wherever it is read (`apply_overrides`); the record stays as
the review made it.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, NamedTuple

from otaku.agents.schema import has_keys
from otaku.agents.supervisor.schema import (
    SCOPE,
    SECTIONS,
    STATE_SCHEMA,
    Record,
    Schema,
    as_integer,
    as_object,
    as_texts,
    conform,
    inherit_scopes,
    is_empty,
    keys_in_scope,
    merge_by_scope,
    merge_patch,
    prune,
    response_schema,
)
from otaku.formatting import parse_json_object

# What the supervisor is shown for a text the record holds empty, which its
# reply must give (`_is_requested`); read back, it says nothing.
_REQUESTED = "[requested]"

# ---------- the special cases' names ----------

# The stage: who left, joined or was renamed — a description standing in
# for a name, once the name is out — which move the characters section,
# whose keys are who is in the scene.
_STAGE = "stage"
_LEFT = "left"
_JOINED = "joined"
_RENAMED = "renamed"

# The setting: its place, opening on a capital as it is saved; its date and
# the days passed since the story began, both moved on by the days rolled
# over, none where an update leaves them out — a date the code cannot move
# required of the next update (`_is_date_stale`).
_SETTING = "setting"
_PLACE = "place"
_DATE = "date"
_DAYS_PASSED = "days_passed"
_DAYS_ROLLED_OVER = "days_rolled_over"
# The texts never requested however empty (`_is_requested`): the date, given
# only where the story says it.
_UNREQUESTED: tuple[tuple[str, ...], ...] = ((_SETTING, _DATE),)
# The conversation: who spoke, was addressed, speaks next or cuts in — each
# a name, kept only of someone in the scene (`_drop_absent_names`).
_CONVERSATION = "conversation"
# The forms a date is read in and written back in alike (`_date_after`):
# the standard library's own (`strptime`), each naming its day, month and
# year so it can move by days — a month's and a weekday's names as the C
# locale writes them — and none a day and a month could swap in (03/04).
_DATE_FORMS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y.%m.%d",
    "%d.%m.%Y",
    "%d %B %Y",
    "%d %b %Y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%B %d %Y",
    "%A, %d %B %Y",
    "%A, %B %d, %Y",
    "%A %d %B %Y",
)

# The tracker sections: on while the author lists items for them, their
# keys made each call — the world's an item each, the characters' one per
# character in the scene, each holding the items.
_WORLD = "world"
_CHARACTERS = "characters"

# The question to the author, which a run hands back beside the state.
QUESTION = "question"


def _check_names() -> None:
    """The schema checked to hold every name the code gives: a section
    renamed fails at import, never on a call."""
    missing = [
        name
        for name in (_WORLD, _CHARACTERS, QUESTION, _STAGE, _SETTING, _CONVERSATION)
        if name not in STATE_SCHEMA["properties"]
    ]
    inside = {
        _STAGE: (_LEFT, _JOINED, _RENAMED),
        _SETTING: (_PLACE, _DATE, _DAYS_PASSED, _DAYS_ROLLED_OVER),
    }
    for section, keys in inside.items():
        held = STATE_SCHEMA["properties"].get(section, {}).get("properties", {})
        missing += [f"{section}.{key}" for key in keys if key not in held]
    if missing:
        raise RuntimeError(f"format/schema.json lacks what the code names: {', '.join(missing)}")


_check_names()


@dataclass(frozen=True)
class StoryStateConfig:
    """What a story has the supervisor track: every section it switches on
    or off (`sections()`' names), and whether it is on, and the author's
    items for the two trackers, each on while it lists any."""

    sections: Mapping[str, bool] = field(default_factory=dict)
    world_trackers: list[str] = field(default_factory=list)
    character_trackers: list[str] = field(default_factory=list)

    @property
    def tracked(self) -> dict[str, bool]:
        """Each section by name, and whether it is followed: switched on,
        or, for a tracker, listing any item."""
        items = _tracker_items(self)
        return {
            section: bool(items[section]) if section in items else self.sections.get(section, False)
            for section in SECTIONS
        }


class StateFacts(NamedTuple):
    """What the play is told of a state, as facts for a framing to list
    (`facts_of`): the setting's, the world's items, and everyone in the
    scene by name with their items, none where they have none."""

    scene: dict[str, Any]
    world: dict[str, Any]
    characters: dict[str, dict[str, Any]]


def sections() -> tuple[str, ...]:
    """The sections a story switches on or off, in the schema's order:
    every one but the two trackers, which are on while they list items."""
    trackers = (_WORLD, _CHARACTERS)
    return tuple(section for section in SECTIONS if section not in trackers)


def in_scene(record: Record) -> list[str]:
    """Who is in the record's scene, as it names them: the characters
    section's keys, each with their items or none."""
    return list(as_object(record.get(_CHARACTERS)))


def cast(record: Record, known: Sequence[str]) -> list[str]:
    """The names a call chooses from: those the story knows (`known`: its
    cards' characters, the player each was brought in for, and the
    characters its lore follows) and whoever is in the record's scene,
    each once."""
    return _unique([*known, *in_scene(record)])


# ---------- the scopes a record makes ----------


def scope_in(record: Record, config: StoryStateConfig) -> Record:
    """The record's `in` keys, of the sections followed, each as the
    record holds it — a text it holds empty shown as "[requested]" where
    the update must give it (`_is_requested`) — the tracker items it
    holds that the author no longer lists (`_add_unlisted`), and everyone
    in the scene (`_add_everyone_present`): what the supervisor is asked
    against."""
    properties = _call_schemas(record, config, "in")
    shown = _mark_requested(properties, _conform(properties, record))
    return _add_everyone_present(_add_unlisted(shown, record, config), record, config)


def scope_out(record: Record, config: StoryStateConfig) -> Schema:
    """The `out` keys the record makes, of the sections followed — a
    character tracker's from who is in the scene — as the JSON schema the
    supervisor's output is held to: what it must hold required
    (`_is_required`), the rest left out where nothing changed — no other
    key allowed."""
    is_stage_empty = not in_scene(record)
    is_date_stale = _is_date_stale(record)
    return response_schema(
        _call_schemas(record, config, "out"),
        record,
        lambda path, node, value: _is_required(
            path, node, value, is_stage_empty=is_stage_empty, is_date_stale=is_date_stale
        ),
    )


def scope_prompt(record: Record, config: StoryStateConfig) -> Record:
    """The record's `prompt` keys, of the sections followed, each as the
    record holds it, an empty one left out — but everyone in the scene
    (`_add_everyone_present`): what the play's context is told."""
    told = prune(_conform(_call_schemas(record, config, "prompt"), record))
    return _add_everyone_present(told, record, config)


def facts_of(told: Record) -> StateFacts:
    """What the play is told of a state (`scope_prompt`'s) as facts, an
    item's name as a sentence reads it (`_sentence_case`)."""
    return StateFacts(
        scene=dict(as_object(told.get(_SETTING))),
        world=_sentence_case(told.get(_WORLD)),
        characters={
            name: _sentence_case(items) for name, items in as_object(told.get(_CHARACTERS)).items()
        },
    )


# ---------- the update ----------


def apply_update(record: Record, update: Record, config: StoryStateConfig) -> Record:
    """The record once `update` (`read_update`'s, requested of `record`)
    is applied (`merge_by_scope`), who is in the scene moved (`_move_scene`), and
    the days passed and the date moved on (`_move_setting`). A tracker's
    item the author no longer lists leaves it (`_drop_unlisted`); any other
    key the update was not requested for is kept as it stood — a section
    switched off, a key this build does not know."""
    applied = _normalize_fields(
        merge_by_scope(record, update, _call_schemas(record, config, "out"))
    )
    if _STAGE in update:
        applied.update(_move_scene(applied, as_object(update.get(_STAGE)), in_scene(record)))
        if _CONVERSATION in update:
            applied[_CONVERSATION] = _drop_absent_names(
                as_object(applied.get(_CONVERSATION)), [*in_scene(record), *in_scene(applied)]
            )
    if _SETTING in update:
        applied[_SETTING] = _move_setting(
            as_object(record.get(_SETTING)),
            as_object(update.get(_SETTING)),
            as_object(applied.get(_SETTING)),
        )
    return _drop_unlisted(applied, config)


def apply_overrides(record: Record, overrides: Record) -> dict[str, Any]:
    """`record` with the author's `overrides` laid on (`merge_patch`),
    what every reader of a state reads."""
    return merge_patch(record, overrides)


def merge_overrides(overrides: Record, patch: Record | None) -> dict[str, Any]:
    """The author's `overrides` once `patch` is merged in (`merge_patch`),
    `null` taking one edit back — each field in its one form
    (`_normalize_fields`). No patch at all takes every edit back."""
    return _normalize_fields(merge_patch(overrides, patch)) if patch is not None else {}


def _normalize_fields(values: dict[str, Any]) -> dict[str, Any]:
    """`values` — a record, or the author's edits of one — with each field
    in the one form every reader shows it in, made so as it is saved, the
    rest as written: the setting's place opening on a capital letter."""
    setting = values.get(_SETTING)
    place = setting.get(_PLACE) if isinstance(setting, Mapping) else None
    if not isinstance(setting, Mapping) or not isinstance(place, str) or not place[:1].islower():
        return values
    return {**values, _SETTING: {**setting, _PLACE: place[:1].upper() + place[1:]}}


def read_update(text: str, schema: Schema) -> Record:
    """The update `text` holds, shaped by `schema` (`scope_out`'s) and read
    leniently: each key taken where it is of its type, and empty where it
    is not. Raises ValueError for a text holding no object, or one holding
    none of the keys requested: an answer to another question is not
    "nothing changed"."""
    data = parse_json_object(text)
    if not set(data) & set(schema["properties"]):
        raise ValueError("the reply holds none of the keys requested")
    return _conform(schema["properties"], data)


# ---------- the special cases ----------


def _stage_schema(node: Schema, present: Sequence[str]) -> Schema:
    """The stage as a call asks for it: who left, joined or was renamed —
    the renames an open map (`has_keys`), empty until a name comes out —
    and on an empty stage, a first call's or one after everyone left, who
    joined alone: everyone in the scene, required (`_is_required`)."""
    if present:
        return node
    return {**node, "properties": {_JOINED: node["properties"][_JOINED]}}


def _move_scene(applied: Record, said: Record, present: Sequence[str]) -> dict[str, Any]:
    """The stage and the characters section of `applied` once an update's
    stage (`said`) moves them: who left of those `present`, who joined of
    those not — a name it reports both ways, or the name a rename gives,
    moving no one — and who was renamed, only someone present
    (`_renames`); the characters section moved by them
    (`_move_characters`). The stage keeps only the moves made."""
    said_left, said_joined = as_texts(said.get(_LEFT)), as_texts(said.get(_JOINED))
    renamed = _renames(said, present)
    here = {name.casefold() for name in present}
    both = {name.casefold() for name in said_left} & {name.casefold() for name in said_joined}
    named = {name.casefold() for name in renamed.values()}
    left = _unique([name for name in said_left if name.casefold() in here - both])
    joined = _unique([name for name in said_joined if name.casefold() not in here | both | named])
    return {
        _STAGE: {**as_object(applied.get(_STAGE)), _LEFT: left, _JOINED: joined, _RENAMED: renamed},
        _CHARACTERS: _move_characters(as_object(applied.get(_CHARACTERS)), left, joined, renamed),
    }


def _move_setting(before: Record, said: Record, setting: Record) -> dict[str, Any]:
    """`setting`, the record's once an update is merged, with the days
    passed and the date moved on by the days the update's setting (`said`)
    says rolled over — `before` the setting it was asked against
    (`_count_days`, `_move_date`)."""
    rolled = max(as_integer(said.get(_DAYS_ROLLED_OVER)) or 0, 0)
    return {
        **setting,
        _DAYS_PASSED: _count_days(before.get(_DAYS_PASSED), rolled),
        _DATE: _move_date(before.get(_DATE), said.get(_DATE), rolled),
    }


def _count_days(before: object, rolled: int) -> int:
    """The days passed since the story began once `rolled` more have
    rolled over: 0 at the story's start, never back."""
    return max(as_integer(before) or 0, 0) + rolled


def _move_date(before: object, said: object, rolled: int) -> str:
    """The setting's date once an update has said what it says of it: the
    date it gives, as written — already the new day's — else the date that
    stood, moved on by the days `rolled` over where its form is one the
    code reads (`_date_after`), and as written where not."""
    given = said.strip() if isinstance(said, str) else ""
    if given:
        return given
    held = before.strip() if isinstance(before, str) else ""
    return _date_after(held, rolled) or held


def _is_date_stale(record: Record) -> bool:
    """Whether the record's date may have stood still while the days rolled
    over: a date it holds, in a form the code cannot move (`_date_after`),
    at a record whose update said days rolled over — so the next update
    must give it again, the day it is now. One the update gave already the
    new day's is asked once more all the same: the record does not say."""
    setting = as_object(record.get(_SETTING))
    held = setting.get(_DATE)
    rolled = as_integer(setting.get(_DAYS_ROLLED_OVER)) or 0
    return (
        rolled > 0 and isinstance(held, str) and bool(held.strip()) and _date_after(held, 0) is None
    )


def _date_after(text: object, days: int) -> str | None:
    """`text`, a date, `days` later and written as it was — its form, and
    its day and month padded or not — None where it is no date in a form
    read here (`_DATE_FORMS`): the one place a date is read."""
    if not isinstance(text, str):
        return None
    written = text.strip()
    for form in _DATE_FORMS:
        try:
            read = datetime.strptime(written, form).date()
        except ValueError:
            continue
        # a day or month of two digits reads either way: a month's name
        # is written unpadded, a date of numbers padded
        named = "%B" in form or "%b" in form
        for is_padded in (False, True) if named else (True, False):
            if _date_text(read, form, is_padded) == written:
                try:
                    return _date_text(read + timedelta(days=days), form, is_padded)
                except OverflowError:
                    return None
    return None


def _date_text(day: date, form: str, is_padded: bool) -> str:
    """`day` written in `form`, its day and month padded to two digits or
    not."""
    if not is_padded:
        form = form.replace("%d", str(day.day)).replace("%m", str(day.month))
    return day.strftime(form)


def _renames(said: Record, present: Sequence[str]) -> dict[str, str]:
    """Of an update's stage, the renames it makes: of someone in the scene
    (`present`), in whatever case, to another name — never of no one there,
    nor to the name they have."""
    here = {name.casefold() for name in present}
    return {
        label: name.strip()
        for label, name in as_object(said.get(_RENAMED)).items()
        if label.casefold() in here
        and isinstance(name, str)
        and name.strip()
        and name.strip().casefold() != label.casefold()
    }


def _drop_absent_names(conversation: Record, present: Sequence[str]) -> dict[str, Any]:
    """`conversation` with each name not of someone `present` — in the scene
    before the update or after it, in whatever case — emptied: nobody, a
    group or someone elsewhere is no one in the conversation."""
    here = {name.casefold() for name in present}
    return {
        key: "" if isinstance(name, str) and name.strip().casefold() not in here else name
        for key, name in conversation.items()
    }


def _move_characters(
    characters: Record,
    left: Sequence[str],
    joined: Sequence[str],
    renamed: Mapping[str, str],
) -> dict[str, Any]:
    """The characters section once who `left` are taken out of it, each
    `renamed` character's entry put under their name — laid over any the
    name held — and who `joined` added with no items: each name once, in
    whatever case."""
    gone = {name.casefold() for name in left}
    names = {label.casefold(): name for label, name in renamed.items()}
    moved: dict[str, Any] = {}
    for character, items in characters.items():
        if character.casefold() in gone:
            continue
        name = names.get(character.casefold(), character)
        key = next((held for held in moved if held.casefold() == name.casefold()), name)
        moved[key] = {**as_object(moved.get(key)), **as_object(items)}
    here = {name.casefold() for name in moved}
    for name in joined:
        if name.casefold() not in here:
            moved[name] = {}
            here.add(name.casefold())
    return moved


def _tracker_items(config: StoryStateConfig) -> dict[str, list[str]]:
    """The author's items by tracker section."""
    return {
        _WORLD: config.world_trackers,
        _CHARACTERS: config.character_trackers,
    }


def _drop_unlisted(record: Record, config: StoryStateConfig) -> dict[str, Any]:
    """`record` holding the tracker items the author lists now, and no
    other: one no longer listed leaves it — every character's — and a
    section left with nothing, the section; a character stays, their items
    or none, for the characters section is who is in the scene. The states
    made before keep theirs."""
    kept = dict(record)
    items = _tracker_items(config)
    world = {
        name: value for name, value in as_object(kept.get(_WORLD)).items() if name in items[_WORLD]
    }
    characters = {
        character: {
            name: value for name, value in as_object(held).items() if name in items[_CHARACTERS]
        }
        for character, held in as_object(kept.get(_CHARACTERS)).items()
    }
    for section, values in ((_WORLD, world), (_CHARACTERS, characters)):
        if values:
            kept[section] = values
        else:
            kept.pop(section, None)
    return kept


def _add_unlisted(shown: Record, record: Record, config: StoryStateConfig) -> dict[str, Any]:
    """`shown`, the state a review is asked against, with the tracker items
    `record` holds that the author no longer lists — the world's, and each
    character's in the scene — after the listed ones: an item reworded
    starts from the value it had. The record the review makes holds them no
    more."""
    items = _tracker_items(config)
    held = as_object(record.get(_CHARACTERS))
    added: dict[str, dict[str, Any]] = {
        _WORLD: _pick_unlisted(record.get(_WORLD), items[_WORLD]),
        _CHARACTERS: {
            name: own
            for name in in_scene(record)
            if (own := _pick_unlisted(held.get(name), items[_CHARACTERS]))
        },
    }
    widened = dict(shown)
    if added[_WORLD]:
        widened[_WORLD] = {**as_object(shown.get(_WORLD)), **added[_WORLD]}
    if added[_CHARACTERS]:
        listed = as_object(shown.get(_CHARACTERS))
        widened[_CHARACTERS] = {
            **listed,
            **{
                name: {**as_object(listed.get(name)), **own}
                for name, own in added[_CHARACTERS].items()
            },
        }
    return _in_schema_order(widened)


def _add_everyone_present(
    shown: Record, record: Record, config: StoryStateConfig
) -> dict[str, Any]:
    """`shown` with everyone in the record's scene under the characters
    section, their items as shown, none where they have none or the story
    tracks none: the one place either model reads who is in the scene. As
    it was where the story does not follow the stage, whose scene no review
    moves."""
    names = in_scene(record)
    if not names or not config.sections.get(_STAGE, False):
        return dict(shown)
    held = as_object(shown.get(_CHARACTERS))
    return _in_schema_order({**shown, _CHARACTERS: {name: held.get(name, {}) for name in names}})


def _pick_unlisted(values: object, listed: Sequence[str]) -> dict[str, str]:
    """Of a tracker's `values`, the items not `listed` that hold a text."""
    return {
        name: value.strip()
        for name, value in as_object(values).items()
        if name not in listed and isinstance(value, str) and value.strip()
    }


def _tracker_properties(
    section: str, items: Sequence[str], present: Sequence[str]
) -> dict[str, Schema]:
    """The keys a tracker section has this call: a text per item for the
    world's, and for the characters' one object of those per character in
    the scene."""
    texts: dict[str, Schema] = {item: {"type": "string"} for item in items}
    if section == _WORLD or not texts:
        return texts
    return {name: {"type": "object", "properties": texts} for name in present}


# ---------- the schema ----------


def _call_schemas(record: Record, config: StoryStateConfig, scope: str) -> dict[str, Schema]:
    """The keys of `scope` a call on `record` has, each with its schema:
    of the sections followed — the stage's and a tracker's keys made, and
    the tracker left out while it has none — and every key no section
    holds."""
    present = in_scene(record)
    items = _tracker_items(config)
    called: dict[str, Schema] = {}
    for name, node in STATE_SCHEMA["properties"].items():
        if name in items:
            made = _tracker_properties(name, items[name], present)
            if made:
                called[name] = {**node, "properties": made}
        elif name == _STAGE and config.sections.get(name, False):
            called[name] = _stage_schema(node, present)
        elif name not in SECTIONS or config.sections.get(name, False):
            called[name] = node
    return keys_in_scope(inherit_scopes(called), scope)


def _is_required(
    path: Sequence[str],
    node: Schema,
    value: object,
    *,
    is_stage_empty: bool,
    is_date_stale: bool,
) -> bool:
    """Whether an update must hold the key at `path`: a text shown as
    "[requested]" (`_is_requested`), who joined an empty stage — everyone
    in the scene there (`_stage_schema`) — and a date the days rolled past
    without moving it (`_is_date_stale`), shown as it stands."""
    key = tuple(path)
    return (
        (is_stage_empty and key == (_STAGE, _JOINED))
        or (is_date_stale and key == (_SETTING, _DATE))
        or _is_requested(path, node, value)
    )


def _is_requested(path: Sequence[str], node: Schema, value: object) -> bool:
    """Whether the key at `path` is a text the update must give: one the
    record shows and the update may give, holding nothing — a value never
    given has not "changed", so a model would leave it out for good — but
    those never requested (`_UNREQUESTED`)."""
    scope = node.get(SCOPE, ())
    return (
        node.get("type") == "string"
        and "in" in scope
        and "out" in scope
        and is_empty(value)
        and tuple(path) not in _UNREQUESTED
    )


def _conform(properties: Mapping[str, Schema], values: Record) -> dict[str, Any]:
    """`values` shaped by `properties` (`schema.conform`), "[requested]"
    written back read as nothing."""
    return conform(properties, values, (_REQUESTED,))


def _mark_requested(
    properties: Mapping[str, Schema], shown: Record, path: tuple[str, ...] = ()
) -> dict[str, Any]:
    """`shown` (`_conform` by `properties`) with each text the update must
    give (`_is_requested`) as "[requested]"."""
    marked: dict[str, Any] = {}
    for name, value in shown.items():
        node = properties.get(name, {})
        if has_keys(node):
            marked[name] = _mark_requested(node["properties"], as_object(value), (*path, name))
        else:
            marked[name] = _REQUESTED if _is_requested((*path, name), node, value) else value
    return marked


# ---------- values ----------


def _unique(names: Sequence[str]) -> list[str]:
    """`names` with a second mention of one — in whatever case — left out."""
    seen: set[str] = set()
    kept: list[str] = []
    for name in names:
        if name.casefold() not in seen:
            seen.add(name.casefold())
            kept.append(name)
    return kept


def _sentence_case(items: object) -> dict[str, Any]:
    """`items`, a tracker's, each name as a sentence reads it: its first
    letter lowercase."""
    return {name[:1].lower() + name[1:]: value for name, value in as_object(items).items()}


def _in_schema_order(values: Record) -> dict[str, Any]:
    """`values`' top-level keys in the schema's order."""
    return {name: values[name] for name in STATE_SCHEMA["properties"] if name in values}
