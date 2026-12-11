---
paths:
  - "otaku/settings/**/*"
  - "otaku/prompts/**/*"
  - "otaku/backend/launch.py"
  - "otaku/backend/app/core/*.py"
  - "otaku/backend/app/paths.py"
  - "otaku/backend/app/settings/*.py"
  - "otaku/backend/app/providers/*.py"
  - "otaku/backend/app/integrations/*.py"
  - "otaku/backend/story/prompts/*.py"
  - "otaku/agents/runner.py"
  - "otaku/agents/extractor/**/*"
  - "otaku/terminal/screens/models/**/*"
  - "otaku/web/static/js/screens/models.js"
  - "otaku/store/migrations/**/*"
  - "otaku/store/schema.py"
  - "otaku/backend/formats/**/*"
  - "scripts/rehearse_migration.py"
---

# Configuration files and migrations

## Configuration files

The app writes `configs/config.toml`, `configs/providers.toml` and
`configs/integrations.toml` once at first run, and `configs/prompts.toml`'s
stub whenever the file is absent; after that it only edits them in
place — the settings migrations, and a value a file owns written from
inside the app (a provider's url and key, the web search key, the
context limit, a prompt) — every edit riding `settings.commit`.
`state.toml` and `models.toml` are otaku's own, rewritten whole.
config.toml, state.toml, prompts.toml and models.toml are read as they
stand; providers.toml and integrations.toml are read at launch and held,
the app's own edits changing file and memory together, a hand edit seen
at the next launch. A write that cannot land is refused (`Unavailable`)
and changes nothing; the story to resume is the one best-effort write.

Every model otaku remembers is PINNED for a role
(`settings.state.ModelRole`), one key each under state.toml's
`[models]`, through one write, `api.app.update(models={role: …})`, and
read back as `/app`'s `models`. The `writing` role is the model in use,
one value both frontends read and write, as `last_story` is: pinning it
switches (its saved settings made current, a local engine loading it),
it is never unpinned — the way off it is another — and `/app.model`
carries its facts. Lore extraction asks the writing model unless another
is pinned for it, set by either picker (the page's "Use for extraction",
the terminal's `x`); one that is the writing model is not saved apart
(`settings.state.save`), and `/app` carries no flag for it; a pinned
model the engine no longer serves fails the pass and holds the status —
never a quiet fall back to the writing model. Dictation has no model until one is pinned (the terminal
picker's dictation view, `d`; the page picker's Dictation role). Decisions have
none until one is pinned either, through `api.app.update` alone: neither
picker has a view for decision models. A role asks a
kind of model (`providers.ModelKind`): a pin of the wrong kind is
refused (`listed_model`). Every model but dictation's is moving into a
story's settings, each a value of its setting; the supervisor's is the
first (`StorySettingSupervisor`'s `model`; the illustrator's prompt
generator model its `prompt_model`), held to what a pin is — the
writing model stored as none, as extraction's is — set by the page
picker's Supervisor role and the terminal picker's `s`, there while a
story is held. A role asking the writing model takes no tag of its own
in either picker. A new
purpose is a model of the story's setting, never a role or a field of
its own — but for the one a role keeps for every story that names none,
the last one chosen: illustration's, which the illustrator draws with
where a story's own (`StorySettingIllustrator.drawing_model`) is none,
and a card's portrait where none is pinned for portraits — a role of
its own, kept for every card. Every choice a story makes pins it too
(`StorySetting.on_save`); the page picker's Illustrator role sets the
story's where one is held, the role's alone where none is.

## Migrations

Three compatibility frameworks, one per artifact that outlives a
release — a format change lands inside one of them, never beside them:

- **Settings** (`otaku/settings/migrations`, prompts.toml's in
  `otaku/prompts/migrations`) — convergent, rerun at every launch,
  self-healing. A change to a built-in template
  (`otaku/prompts/templates/framing_card.hbs`) lands with the text it
  replaces, frozen from the last release tag beside the migrations under
  the same name, the version appended, as plain text
  (`otaku/prompts/migrations/framing_card-0.7.0.txt`): the refresh that
  carries it to the prompts.toml files still holding the old text is
  built from that folder, and a template changed without it stays old in
  every existing file — no test can tell.
- **Database** (`otaku/store/migrations`) — the versioned ladder, its
  package docstring the whole of it.
- **Export format** (`otaku/backend/formats`) — the import
  parser is the upward migration.

Before a release, all three are exercised against REAL artifacts of the
last released version, not only the suites' synthetic fixtures: a state
dir the released build wrote must launch clean (settings converge, the
database ladders up), and a document it exported must import
(`scripts/rehearse_migration.py`).
