"""Model-facing text templates: prompts.toml.

Every string otaku puts in front of a model is a template here, loaded
once into a `Prompts` value. The direction commands write their template
into a turn's `template` verbatim — nothing is filled at write time, so
the turn keeps the wording this file had when it played; `{{name}}` and
`{{body}}` mark where the turn's own name and text slot in at wire time.
Every template is written in otaku's subset of Handlebars (`templating`):
a name in double braces, the blocks `{{#if}}`, `{{#unless}}` and
`{{#each}}`; a single brace is text. A template may include a PARTIAL —
a key of that kind, `supervisor_rules_partial` — by the key's name before
its kind, `{{> supervisor_rules}}` (`templating.include`): the partial's
text as the file has it, read in the same render as the template's. A
partial includes none.
The lore templates build the memory, and the supervisor's ask what a
reply changed; `recap_header` carries the finished
scene summaries back into the request, and `pinned_header` opens the
pinned messages quoted among them; a tool's prompt is sent while the
tool is switched on, never stored — and is the one text edited from
inside the app (`set_prompt`).

The built-in texts are files in `templates/`, one per key, read once at
import (`DEFAULTS`), each named for its key with the type first
(`file_of`): `card_framing` is `framing_card.hbs`. A template is its
file's text but for the one final newline an editor leaves, so one that
ends in a newline of its own ends its file with a blank line.
`migrations` carries a changed built-in to the files still holding the
old one.

The stub is written on first use with every template active; once the
file exists it is the source — edit a value to change it, delete the
file to regenerate the release defaults. A key absent from the file
falls back to the built-in, and a malformed file or template — or one
missing a name it requires — is IGNORED with a returned warning: a bad
override must never cost a session, and this module never prints (the
launch folds warnings into the app's notices). A name a template reads
that nothing fills is said too, the template kept: it renders empty.
"""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from types import MappingProxyType

from otaku import templating
from otaku.formatting import toml_string
from otaku.settings import commit, read_settings, write_atomic

_HEADER = [
    "# otaku prompt templates — every prompt otaku sends, active and editable.",
    "# Edit a value to change it; delete this file to regenerate it with the",
    "# current release's built-in defaults. Placeholders in {{double braces}} are",
    "# required — a template missing one is reported and ignored.",
]


# How a partial's key ends: the templates other templates include, by the
# key's name before it.
_PARTIAL = "_partial"


def file_of(key: str) -> str:
    """The stem of `key`'s file: the key with its type — the word after
    its last underscore, `framing`, `prompt`, `header` or `partial` — moved first."""
    name, _, kind = key.rpartition("_")
    return f"{kind}_{name}"


def read_template(path: Traversable) -> str:
    """A template as its file holds it: the text but for the one final
    newline an editor leaves."""
    return path.read_text(encoding="utf-8").removesuffix("\n")


def template(key: str, *required: str, optional: tuple[str, ...] | None = ()) -> str:
    """A field of `Prompts`, before it so the class can call it: `key`'s
    built-in text, read from its file; the names a template for it cannot
    do without, and those it may read besides — None for any, a card's
    fields being the card's own (`context.cards`) — for `load`; the key
    itself beside them."""
    built_in = read_template(files(__name__) / "templates" / f"{file_of(key)}.hbs")
    placeholders = None if optional is None else frozenset((*required, *optional))
    metadata = {"key": key, "required": required, "placeholders": placeholders}
    return field(default=built_in, metadata=metadata)


@dataclass(frozen=True)
class Prompts:
    """Every template, in the order the stub writes them: its built-in
    text, the names an override cannot drop — every one the built-in
    uses, unless a comment says otherwise — and those it may read
    besides. `{{name}}` is what the command is about, and `{{body}}`
    decides where the turn's own text sits relative to the ((OOC:))
    enclosure: dropping either silently changes what the model is told.
    Each template reads with its partials included, so what the code
    reads is whole; the stub writes them as written."""

    me_framing: str = template("me_framing", "name", "body")
    you_framing: str = template("you_framing", "name", optional=("body",))
    ooc_framing: str = template("ooc_framing", "body")
    # {{dice}} is the roll itself — without it the numbers never reach the
    # model and the command is a no-op wearing a frame; {{name}} the spec.
    roll_framing: str = template("roll_framing", "dice", "body", optional=("name",))
    # A chapter's start, as the model reads the row that opens one: out of
    # character, so it is read as the story's structure and never as a line
    # to answer; its title (`{{body}}`), unnumbered — without it the model
    # reads a heading naming nothing.
    chapter_framing: str = template("chapter_framing", "body")
    # A card's block, a line per field, each in an {{#if}} of its own so a
    # field the card has not leaves no label behind (`context.cards.card_to_wire`).
    # Only {{name}} is required: a field left out is a choice — omitting
    # {{examples}} is how a reader keeps examples off the wire.
    card_framing: str = template("card_framing", "name", optional=None)
    # The block of a card none of whose fields above came up — a card made
    # from a picture, say: its name alone, no label introducing nothing.
    card_empty_framing: str = template("card_empty_framing", "name", optional=None)
    # The text wire's standing instruction, before the premise in the turn
    # that precedes the story: the model turn must follow SOME turn — alone
    # it degenerates — and a premise may be empty; without {premise} the
    # story's own text never reaches the model over the text wire.
    story_framing: str = template("story_framing", "premise")
    extract_prompt: str = template("extract_prompt", "cast", "journals", "chunk")
    # The story-so-far rollup over the scene summaries: the narrator's
    # ledger, third person like the summaries it combines.
    scene_history_prompt: str = template("scene_history_prompt", "summaries")
    # A character's rollup over their own journal: their memory, so it keeps
    # the entries' first-person voice.
    journal_history_prompt: str = template("journal_history_prompt", "name", "entries")
    # What the supervisor is asked after a reply (`agents.supervisor`), after
    # the story as the play sent it: the names to call characters by (`cast`),
    # the state as last tracked, the messages since, and the rules — the split
    # mark `{{*new_messages}}` where those messages go, as turns of their own,
    # the text around it injected.
    supervisor_full_prompt: str = template(
        "supervisor_full_prompt", "current_state", "new_messages", optional=("cast",)
    )
    # What the supervisor is asked in a request of its own, the story's last
    # messages alone: the story's premise (`premise`, without the injections
    # beside it in the play's system message), the few messages before the
    # state (`preceding_messages`, empty at the story's start), the names to
    # call characters by (`cast`),
    # the state as last tracked, those since, and the rules — the split marks
    # `{{*preceding_messages}}` and `{{*new_messages}}` where those messages
    # go, as turns of their own, the text around them injected.
    supervisor_short_prompt: str = template(
        "supervisor_short_prompt",
        "current_state",
        "new_messages",
        optional=("premise", "preceding_messages", "cast"),
    )
    # The rules, a part of the supervisor's prompts rather than one of its own,
    # each including it (`{{> supervisor_rules}}`): what to report of the
    # story's state, whatever the model is shown to judge by — with the
    # response's shape (`response_json`), the author's answers so far
    # (`question`, `answer`), the author's items per tracker
    # (`world_trackers`, `character_trackers`), the sections the story follows
    # (`tracked.<section>`, each true or false), and the names to choose from
    # (`cast`).
    supervisor_rules_partial: str = template(
        "supervisor_rules_partial",
        "clarifications",
        "response_json",
        optional=("world_trackers", "character_trackers", "tracked", "cast"),
    )
    # What the illustrator is asked to picture (`agents.illustrator`), after
    # the whole story as it stands at the message pictured, its last: the
    # names to call characters by (`cast`), and the rules — what to describe
    # of the moment, the answer's shape with what each key is for
    # (`response_json`).
    illustrator_full_prompt: str = template(
        "illustrator_full_prompt", "response_json", optional=("cast",)
    )
    # What the illustrator is asked in a request of its own, the story's
    # last messages alone: the premise (`premise`), the names (`cast`), the
    # last messages, the one pictured last, and the rules, as the full
    # prompt's (`response_json`) — the split mark `{{*last_messages}}` where
    # the messages go, as turns of their own, the text around them injected.
    illustrator_short_prompt: str = template(
        "illustrator_short_prompt", "last_messages", "response_json", optional=("premise", "cast")
    )
    # What a drawing engine is sent for a message's picture: the picture as
    # the illustrator described it, the story's own addition after it
    # (`prompt`), and the pictures sent along, in order (`references`, each
    # its `number` and `label`).
    drawing_message_prompt: str = template(
        "drawing_message_prompt", "prompt", optional=("references",)
    )
    # The state the supervisor tracked, framed for the narrator before the
    # reader's newest line: `{{state}}` what of its record the narrator is told,
    # and the same listed as facts — `{{scene_facts}}` the setting's,
    # `{{world_facts}}` the world's items, `{{character_facts}}` every
    # character on stage with their items — for `{{#each}}` to walk;
    # `{{tracked}}` as the rules have it; empty, it is not sent.
    state_framing: str = template(
        "state_framing",
        optional=("state", "tracked", "scene_facts", "world_facts", "character_facts"),
    )
    # A library card written from its pictures, every one riding the request;
    # `{{name}}` the card's name, empty while it has none of its own yet, and
    # not required: a template may leave the naming to the model; nor is
    # `{{language}}`, the language the card is written in.
    card_from_picture_prompt: str = template(
        "card_from_picture_prompt", optional=("name", "language")
    )
    # What the model in use is asked for a library card's portrait, from the
    # card's text: how the character looks, which the drawing engine is sent
    # as the picture in words — `{{name}}` the card's name, and the fields
    # that tell how they look and carry themselves: `{{tagline}}`,
    # `{{description}}`, `{{personality}}`.
    picture_from_card_prompt: str = template(
        "picture_from_card_prompt", optional=("name", "tagline", "description", "personality")
    )
    # The line over the recap's summaries — the story so far, the scene
    # summaries — that stand in for the middle of the story (`context.assembler`).
    recap_header: str = template("recap_header")
    # The line over the pinned messages the recap quotes after a summary.
    pinned_header: str = template("pinned_header")
    # The tools' prompts: what tells the model how a tool is used
    # (`backend.story.tools`). Sent as an injection while the tool is switched
    # on for the story — bare in the system message, inside the OOC enclosure
    # in chat — so neither carries an enclosure of its own.
    tool_questions_prompt: str = template("tool_questions_prompt")
    tool_notes_prompt: str = template("tool_notes_prompt")
    tool_system_info_prompt: str = template("tool_system_info_prompt")
    tool_web_search_prompt: str = template("tool_web_search_prompt")
    # What a tool's RESULT is framed as, as the model reads it: the tool
    # turn's text, out of character, the tool named (`{{tool}}`) — without
    # {{body}} the model reads a label and nothing more.
    tool_framing: str = template("tool_framing", "body", optional=("tool",))
    # The canvas over the chat wire: the story is one text the model goes on
    # with, the instruct model told to behave as a text completion would
    # (`StorySettingEmulateTextCompletion`).
    emulate_text_completion_prompt: str = template("emulate_text_completion_prompt")

    def __post_init__(self) -> None:
        partials = {
            f.name.removesuffix(_PARTIAL): getattr(self, f.name)
            for f in fields(self)
            if f.name.endswith(_PARTIAL)
        }
        for f in fields(self):
            if not f.name.endswith(_PARTIAL):
                whole = templating.include(getattr(self, f.name), partials)
                object.__setattr__(self, f.name, whole)


# Every built-in template, by key, in the order the stub writes them — as
# written, its partials' tags in it.
DEFAULTS: Mapping[str, str] = MappingProxyType({f.name: str(f.default) for f in fields(Prompts)})
# The names each key's template may read — None for any (`template`).
PLACEHOLDERS: Mapping[str, frozenset[str] | None] = MappingProxyType(
    {f.name: f.metadata["placeholders"] for f in fields(Prompts)}
)


def load(path: Path) -> tuple[Prompts, list[str]]:
    """The templates, with the file's overrides applied over the
    built-ins, plus the warnings to show — a malformed file, an unknown
    key, a malformed template, one missing a name it requires or a
    partial its built-in includes (ignored, each with its sentence), and
    a name a template reads that nothing fills (kept: it renders empty).
    Each is held to its rules as written, a partial's names its own."""
    if not path.exists():
        return Prompts(), []
    warnings: list[str] = []
    try:
        raw = tomllib.loads(read_settings(path))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        return Prompts(), [f"Ignoring {path.name} ({e})."]
    required = {f.name: f.metadata["required"] for f in fields(Prompts)}
    unknown = sorted(set(raw) - set(required))
    if unknown:
        # A key otaku no longer reads (or a typo) would otherwise sit
        # there looking active while doing nothing — say so once.
        warnings.append(f"{path.name}: ignoring unknown prompt key(s): {', '.join(unknown)}.")
    overrides: dict[str, str] = {}
    for key, needed in required.items():
        value = raw.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            warnings.append(f"{path.name}: {key} must be a string — ignored.")
            continue
        error = templating.check(value)
        if error is not None:
            warnings.append(f"{path.name}: {key} is malformed ({error}) — ignored.")
            continue
        used = templating.names(value)
        # a name the built-in has as a split mark is missing where it is none
        split_at = templating.split_marks(DEFAULTS[key])
        split_marks = templating.split_marks(value)
        missing = [
            "{{*" + p + "}}" if p in split_at else "{{" + p + "}}"
            for p in needed
            if p not in (split_marks if p in split_at else used)
        ]
        missing += [
            "{{> " + name + "}}"
            for name in sorted(templating.partials(DEFAULTS[key]) - templating.partials(value))
        ]
        if missing:
            warnings.append(f"{path.name}: {key} is missing {', '.join(missing)} — ignored.")
            continue
        known = PLACEHOLDERS[key]
        unfilled = sorted(used - known) if known is not None else []
        if unfilled:
            listed = ", ".join("{{" + name + "}}" for name in unfilled)
            warnings.append(f"{path.name}: {key} reads {listed}, which nothing fills.")
        overrides[key] = value
    return Prompts(**overrides), warnings


def write_stub(path: Path) -> bool:
    """Write the first-run file — every template active, round-trip
    exact. True when it wrote; an existing file is never overwritten."""
    if path.exists():
        return False
    lines = [*_HEADER, ""]
    for key, value in DEFAULTS.items():
        lines.append(f"{key} = {toml_string(value)}")
        lines.append("")
    write_atomic(path, "\n".join(lines))
    return True


def set_prompt(path: Path, backups_dir: Path, key: str, text: str) -> bool:
    """Write one prompt into the file — the in-app edit: the block
    `key = '''…'''` replaced whole, or appended when the file has no
    such key; an empty `text` DROPS the key, so the file reads as the
    built-in again. The pre-edit file is kept as a dated backup first,
    as every settings edit is (`settings.commit`); a file not there yet
    is simply written. True once the file holds it; False when it could
    not be read or written."""
    try:
        before = read_settings(path) if path.exists() else None
    except OSError:
        return False
    after = with_prompt(before or "", key, text)
    if before == after:
        return True
    if before is None:
        try:
            write_atomic(path, after)
        except OSError:
            return False
        return True
    return commit(path, backups_dir, before, after)


def with_prompt(text: str, key: str, value: str) -> str:
    """The file's text with `key`'s block set to `value` — replaced,
    appended, or dropped for an empty value: `set_prompt`'s pure half.
    Line-wise, tracking the triple-quoted strings — the single-quoted
    literals `toml_string` writes, and the double-quoted ones a hand may —
    so a prompt BODY that spells `key = ` at the head of a line is never
    taken for the key."""
    out: list[str] = []
    inside: str | None = None  # the quote of a triple-quoted value open, where keys cannot begin
    dropping = False  # …the old block, being left out
    found = False
    for line in text.split("\n"):
        before, inside = inside, _open_quote_after(line, inside)
        if dropping:
            dropping = inside is not None
            continue
        if before is None and line.startswith(f"{key} = "):
            found = True
            if value:
                out.append(f"{key} = {toml_string(value)}")
            dropping = inside is not None
            continue
        out.append(line)
    if value and not found:
        if out and out[-1]:
            out.append("")
        out += [f"{key} = {toml_string(value)}", ""]
    return "\n".join(out)


def _open_quote_after(line: str, quote: str | None) -> str | None:
    """The triple quote of the string still open after `line`, given
    `quote` open before it — None for none: a quote opens a string where
    none is open, and closes only one its own kind opened."""
    at = 0
    while True:
        if quote is None:
            found = [(line.find(kind, at), kind) for kind in ("'''", '"""')]
            opened = [(where, kind) for where, kind in found if where >= 0]
            if not opened:
                return None
            where, quote = min(opened)
        else:
            where = line.find(quote, at)
            if where < 0:
                return quote
            quote = None
        at = where + 3
