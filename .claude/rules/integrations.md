---
paths:
  - "otaku/integrations/**/*"
  - "otaku/providers/**/*"
  - "otaku/settings/integrations.py"
  - "otaku/settings/migrations/integrations_file.py"
  - "otaku/backend/app/integrations/*.py"
  - "otaku/backend/app/providers/*.py"
  - "otaku/backend/app/reports/*.py"
  - "otaku/web/api/app/integrations.py"
  - "otaku/backend/story/tools.py"
  - "otaku/terminal/screens/dossier/tools.py"
  - "otaku/web/static/js/screens/tools.js"
  - "otaku/agents/**/*"
---

# Providers and integrations

## Integrations

What otaku asks for something other than a completion is the
`integrations` package, laid out as the providers are: one registry,
its own file (`configs/integrations.toml`, typed in
`settings.integrations`), the keys sealed and resolved alike. The launch
binds them into ONE value (`Integrations.bind`) handed to the app, which
never reads a section; a section no integration is named for is passed
over in silence, where a provider's is reported.

Drawing has ENGINES and PRESETS, two things: an engine is configured
— its subsection of the drawing section, how it is reached and what it
reads of its own (ComfyUI's `workflow`, the reader's own file) — and
offers its presets, each a way it draws, understood as the engine needs
(ComfyUI's are its workflows); the file names no preset. A preset is
named `engine/name` (`comfyui/klein`), and everything outside the
integration — a story's setting, a card's portrait, a frontend — chooses
a preset, never an engine.

Every integration that sends a request writes it to the integrations
log (`logging.IntegrationsLog`, a log of its own beside the models'
request log, read with `otaku logs integrations`): the actual request —
its method, url and body as sent, never its headers, which carry the key
— before it goes, and the response once it is back, its JSON as it came
or a file's type and size.
Each integration sends its requests on its own and records them through
`integrations.base.RequestRecorder`, under the integration and, for a
drawing, its engine. The log reaches them through the
registry (`Integrations.bind`'s `integration_sink`), so a new integration writes
through it too. A drawing engine writes every POST; a read it only polls
or probes — ComfyUI's history, its system report, a class's inputs, the
picture fetched — is not written.

No search engine is named outside `integrations/web_search.py` — not in
the file, the api or a frontend's facts; the page's key dialog names
them as copy alone. Both frontends give the key ONE box on the Tools
tab's web search row (the page's `keyButton`, the terminal's `key`
field), over `api.integrations.web_search`. What is asked of an
integration and what is made of its answer is the asker's: the web
search tool composes what the model reads.

## Card sites

No card site is named outside `integrations/cards.py`, the one
place a link becomes a card's file. What a link gives is always a card
FILE, imported as a picked file is (`library.cards.services.fetch_card`;
a JSON card with its picture beside it packed into one CHARX,
`formats.cards.pack_charx`), so no import learns a site — with, beside
it, the line the site shows the card under where it has one, which a
card made of the file takes as its tagline (the page sends it back with
the file, as `tagline`). The fetch
runs off the app's thread (`any_thread`), and a new site is a function,
and its name and hosts in the module's table (`_SITES`), which both
dialogs list as the supported sites (`api.integrations.cards`).

## Locality

Where a server runs is `providers.Locality`, whose docstring holds each
reader's safe side for `UNKNOWN`: a model's place is
`client.locality_of(model)`, a provider's `client.locality`. A new
reader of the flag decides the same way, in both frontends, and the enum
has no boolean shortcut on purpose.

## Pictures on the wire

Where a picture rides is answered once, `client.pictures_ride(model)`,
and asked alike by the assembler (through `request.assemble`) and the
lore pass (`extraction._scene_pictures`); an engine's quirk lives on its
client (`OpenAICompletion.pictures_ride`), never as a capability.
