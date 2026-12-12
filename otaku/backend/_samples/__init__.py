"""The sample stories a first launch lands, shipped in this folder as
the package's own data: each document, its pictures in `images/`, the
cards its characters become (`cards.toml`), its illustrations
(`illustrations.toml`) and its supervisor's states (`<name>.json`),
seeded through the app's own import, intake and library — no pass runs
and no model is called. The launch calls `seed` on
a database created from scratch."""

import re
import tomllib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from otaku.backend.api import Api
from otaku.backend.app.core.services import App
from otaku.backend.app.pictures.services import RawFile, read_picture, save
from otaku.backend.errors import NotFound, Refused
from otaku.backend.formats.stories.imports import import_states
from otaku.backend.story.settings.services import StorySettingSupervisor
from otaku.providers import DrawingAspect
from otaku.store.files import FileType
from otaku.store.pictures import Attachment

# What the launch says once a sample landed (`LaunchFacts.hint`).
HINT = (
    "Sample stories were imported so you can look around — type to play on, "
    "/stories switches between them, or see every command with /help · "
    "/model chooses a model · /new starts your own play."
)
# Every picture the samples ship, a message's and a card's alike, in one
# folder beside the documents.
_IMAGES_FOLDER = "images"
# A sample's pictures ship in `_IMAGES_FOLDER`, named for the message they
# belong to: `river.15.1.jpg` is the first picture of river.md's
# 15th message. The document itself carries no picture — the export
# format never does — so the first launch puts them on the message
# through the app's own intake, as a reader's attachment would land.
_SAMPLE_PICTURE = re.compile(r"^(?P<stem>.+)\.(?P<message>\d+)\.(?P<order>\d+)\.[A-Za-z0-9]+$")
# Which of the samples' characters are kept in Characters, beside them.
_SAMPLE_CARDS = "cards.toml"
# The pictures the samples' messages show as illustrations, beside them.
_SAMPLE_ILLUSTRATIONS = "illustrations.toml"
# A sample's states ship beside it under its name: river.json.
_STATES_SUFFIX = ".json"
# The items each sample's supervisor tracks, its states holding them: the
# world's, and each character's — set before its states land.
_SAMPLE_TRACKERS = {
    "river.md": ("weather, the river, the map", "mood, goal"),
    "tour.md": ("weather, the company's money, the iron trunk", "mood, goal"),
}
# The text fields a manifest row may set on its card, beside `examples`.
_CARD_TEXTS = ("tagline", "description", "personality", "scenario", "greeting")


def seed(app: App) -> list[str]:
    """A database created from scratch is seeded with the shipped sample
    stories, through the import operation's own machinery — native
    imports, so no pass runs and no model is called — and remembered, so
    the user lands (and stays) in the middle of a playable story. Every
    samples/*.md lands, in name order, its pictures, its characters'
    cards, its trackers and its states with it, and the app settles in the
    FIRST of them: the short story is the landing, the rest wait in
    /stories. Returns what went wrong, as notices."""
    api = Api(app)
    notices: list[str] = []
    landed: list[int] = []
    for file in sorted(Path(__file__).parent.glob("*.md")):
        try:
            imported = api.imports.create(
                text=file.read_text(encoding="utf-8"), file_name=file.name
            ).value
        except (Refused, OSError) as e:
            # Best effort, per file: a damaged sample says so and the
            # others still land. A first launch is the worst possible
            # place for a traceback.
            notices.append(f"The sample story {file.name} could not be imported ({e}).")
        else:
            landed.append(imported.story_id)
            notices += _seed_pictures(app, imported.story_id, file)
            notices += _seed_cards(api, imported.story_id, file)
            notices += _seed_illustrations(app, imported.story_id, file)
            if file.name in _SAMPLE_TRACKERS:
                world, characters = _SAMPLE_TRACKERS[file.name]
                api.stories.settings.update(
                    imported.story_id,
                    StorySettingSupervisor.name,
                    values={"world_trackers": world, "character_trackers": characters},
                )
            notices += _seed_states(app, imported.story_id, file)
    if landed:
        api.settings.update(last_story=landed[0])
    return notices


def _seed_pictures(app: App, story_id: int, document: Path) -> list[str]:
    """The sample's pictures, shipped in `_IMAGES_FOLDER`
    (`_sample_pictures`), into the story the way a reader's land: read
    through the one intake — sniffed, oriented, downsized, thumbnailed
    — saved under the story's number, and put on the message each
    belongs to. Best effort per picture: one that cannot be read, or
    names a message the document lacks, says so — the notices returned —
    and the rest land."""
    notices: list[str] = []
    folder = document.parent / _IMAGES_FOLDER
    names = sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []
    ids = app._store.stories.get_messages_ids(story_id)
    by_message: dict[int, list[Attachment]] = {}
    for number, name in _sample_pictures(names, document.stem):
        path = folder / name
        try:
            if not 1 <= number <= len(ids):
                raise NotFound(f"{document.name} has no message {number}")
            picture = read_picture(RawFile(path.read_bytes(), name))
        except (Refused, OSError) as e:
            notices.append(f"The sample picture {name} could not be added ({e}).")
            continue
        by_message.setdefault(number, []).append(
            save(app._store.files, FileType.STORY, picture, story_id, Attachment)
        )
    for number, attachments in by_message.items():
        app._store.messages.set_attachments(ids[number - 1], attachments)
    return notices


def _seed_cards(api: Api, story_id: int, document: Path) -> list[str]:
    """The sample's characters into Characters, as the samples' own
    manifest names them (`_SAMPLE_CARDS`): each made from its story's
    character and linked to it, the fields the row gives laid over what
    the character brought (`_card_fields`), and its portrait — a picture
    shipped in `_IMAGES_FOLDER` — added where one is named. Best
    effort per card: one that cannot be made says so — the notices
    returned — and the rest land."""
    manifest = document.parent / _SAMPLE_CARDS
    try:
        rows = tomllib.loads(manifest.read_text(encoding="utf-8")).get("card", [])
    except (OSError, tomllib.TOMLDecodeError):
        return []  # no manifest, no cards: the stories stand on their own
    notices: list[str] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("story") != document.stem:
            continue
        name = str(row.get("name", ""))
        try:
            found = api.stories.characters.list(story_id, name=name)
            if not found:
                raise NotFound(f"{document.name} has no character {name}")
            card = api.cards.create(story_id=story_id, character_id=found[0].id).value
            fields = _card_fields(row)
            if fields:
                api.cards.update(card.id, **fields)
            if row.get("picture"):
                path = document.parent / _IMAGES_FOLDER / str(row["picture"])
                api.cards.pictures.create(card.id, file=RawFile(path.read_bytes(), path.name))
        except (Refused, OSError) as e:
            notices.append(f"The sample card {name} could not be added ({e}).")
    return notices


def _seed_illustrations(app: App, story_id: int, document: Path) -> list[str]:
    """The sample's illustrations, as the samples' own manifest names them
    (`_SAMPLE_ILLUSTRATIONS`): each picture shipped in `_IMAGES_FOLDER`
    taken in as a drawing is, laid on the message it names by its number,
    with the prompt it was drawn from and its caption — a message's first
    the one it shows. Best effort per picture: one that cannot be read, or
    names a message the document lacks, says so — the notices returned —
    and the rest land."""
    manifest = document.parent / _SAMPLE_ILLUSTRATIONS
    try:
        rows = tomllib.loads(manifest.read_text(encoding="utf-8")).get("illustration", [])
    except (OSError, tomllib.TOMLDecodeError):
        return []  # no manifest, no illustrations
    notices: list[str] = []
    ids = app._store.stories.get_messages_ids(story_id)
    shown: dict[int, int] = {}  # each message's first illustration
    for row in rows:
        if not isinstance(row, dict) or row.get("story") != document.stem:
            continue
        name = str(row.get("picture", ""))
        try:
            number = int(row.get("message", 0))
            if not 1 <= number <= len(ids):
                raise NotFound(f"{document.name} has no message {number}")
            path = document.parent / _IMAGES_FOLDER / name
            picture = save(
                app._store.files,
                FileType.DRAWING,
                read_picture(RawFile(path.read_bytes(), name)),
                story_id,
                Attachment,
            )
        except (Refused, OSError, ValueError) as e:
            notices.append(f"The sample illustration {name} could not be added ({e}).")
            continue
        prompt = str(row.get("prompt", ""))
        caption = str(row.get("caption", ""))
        aspect = DrawingAspect.from_value(row.get("aspect")) or DrawingAspect.LANDSCAPE
        added = app._store.illustrations.add(
            story_id,
            message_id=ids[number - 1],
            prompt_response={"caption": caption, "prompt": prompt, "characters": []},
            drawing_request={
                "positive_prompt": prompt,
                "negative_prompt": "",
                "aspect": aspect.value,
                "seed": 0,
                "references": [],
            },
            picture=picture,
        )
        shown.setdefault(number, added)
    for illustration in shown.values():
        app._store.illustrations.set_selected(illustration)
    return notices


def _card_fields(row: dict[str, Any]) -> dict[str, Any]:
    """What a manifest row sets on its card (`_CARD_TEXTS`, `examples`),
    each as `api.cards.update` takes it; a field the row leaves out keeps
    what the character brought."""
    fields: dict[str, Any] = {key: str(row[key]) for key in _CARD_TEXTS if row.get(key)}
    if row.get("examples"):
        fields["examples"] = tuple(str(example) for example in row["examples"])
    return fields


def _seed_states(app: App, story_id: int, document: Path) -> list[str]:
    """The sample's states, shipped beside it (`_STATES_SUFFIX`), put at
    the messages they stand at through the states file's own import. Best
    effort: a file that cannot be read says so — the notice returned —
    and the story lands without them; a sample shipping none lands none."""
    path = document.with_name(document.stem + _STATES_SUFFIX)
    if not path.is_file():
        return []
    try:
        import_states(app._store, story_id, path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        return [f"The sample states {path.name} could not be added ({e})."]
    return []


def _sample_pictures(names: Iterable[str], stem: str) -> list[tuple[int, str]]:
    """The pictures shipped for the sample `stem` among `names`, each
    with the number of the message it belongs to, in message and then
    picture order (`_SAMPLE_PICTURE`): the shipped layout's one rule."""
    found: list[tuple[int, int, str]] = []
    for name in names:
        match = _SAMPLE_PICTURE.match(name)
        if match is not None and match.group("stem") == stem:
            found.append((int(match.group("message")), int(match.group("order")), name))
    return [(message, name) for message, _order, name in sorted(found)]
