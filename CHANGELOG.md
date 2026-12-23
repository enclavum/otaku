# Changelog

See also the tentative roadmap: [ROADMAP.md](https://github.com/enclavum/otaku/blob/main/ROADMAP.md)

## [0.12.2] - 2026-12-..

Improvements:

- Terminal interface: added the `/set wrap off|words|hyphens` command to change the word wrap mode.
- Web interface: added the "About" window, opened by clicking the app icon.
- Other minor updates.

## [0.12.1] - 2026-12-19

Bug fixes.

## [0.12.0] - 2026-12-12

Illustrator agent (web interface only):

- Supported backends:
  - ComfyUI
  - OpenRouter
  - SD WebUI: AUTOMATIC1111, Forge, SD.Next, stable-diffusion.cpp
  - the generic provider: through the OpenAI images API
- **Choose the model** (or ComfyUI workflow) you want **in the Models window**, on the Illustrator
  tab.
- ComfyUI integration: otaku displays the list of saved workflows in the Models window. After
  you've chosen a workflow, no other configuration is needed (no export, import, etc.). Disclaimer:
  may not work with all workflows.
- To add an **illustration to the current scene**, click the illustration button next to the
  prompt *while it's empty*. If you don't like the illustration, you can click "Redraw" under it
  to draw it again, or the edit button in its top right corner to edit its prompt first. With
  multiple illustrations in the same place, you can browse them and choose the one you like the
  best; the others are kept unless you delete them.
- To create an **arbitrary picture**, type your prompt and click the illustration button. In canvas
  mode, use the `/draw` command for it.
- You can choose between three picture shapes (wide, tall and square) by right-clicking or holding
  the illustration button.
- In the character cards library, you can create a character portrait based on the card text.
  There's also the opposite operation — create card text based on the portrait(s), which was added
  in an earlier version.

**Book view**. You can read your story as a book, with page turns, by clicking the button in the
left panel. In the book, you have the option to hide your turns.

## [0.11.1] - 2026-12-03

Improvements:

- Add a "regenerate" button to the expanded state panel in the web interface — it can be used if the
  supervisor hasn't fully captured the story state.
- Allow the supervisor a longer answer, so that more custom trackers can be configured.

## [0.11.0] - 2026-11-29

*Disclaimer*: the supervisor agent is still in beta, and
[its prompts](https://github.com/enclavum/otaku/tree/main/otaku/prompts/templates) are being
tuned for better story state tracking.

Agents:

- Added a **story supervisor agent**, acting as a short-term memory tracker. It tracks the place and
  time, who joined the scene, who left, who spoke, etc. — you can set whatever else you want to
  track in the agent settings. The state is then injected back into the context. The state can be
  viewed and edited in the web interface by clicking the top short-view row, and in the terminal by
  pressing Ctrl+K.
- The **warm-up agent** now also automatically prefills the KV cache on any change deep in the story
  that breaks the cache (e.g., a new summary kicking in, the system message changed).
- The **extractor** (long-term memory) and the warm-up call have become agents too, and can be
  turned on/off on the new Agents tab in the story dossier.

Improvements:

- The model picker and the story Tools tab in the web interface are redesigned.
- Prompts and templates are migrated to Handlebars syntax (a subset of it).

CLI:

- The `otaku logs` command is reworked, adding the `-f` (keep printing new entries) and `-n`
  (how many entries to show) flags and removing the date parameter. Added a log for the agents.

## [0.10.0] - 2026-11-11

Character cards:

- Import from card sites: paste links into the Import cards dialogue. Supported sites: Character
  Tavern, Chub, Pygmalion, RisuRealm and Wyvern, as well as bare images from Civitai — you can
  generate a card from an image with "Generate from picture" (below).
- Generation from pictures. Add a bare picture to the characters library, then press "Generate
  from picture" in its card; the model writes the card from all of the card's pictures. It needs a
  model that can see pictures.
- Support for CHARX and RisuAI cards.
- Export cards in any format.

Dictation:

- Added in both the web interface and the terminal. Choose a speech-to-text model in the model
  picker, then start dictation with the mic button in the web interface, or with Ctrl+G in the
  terminal. What you say is written into the prompt line, to edit before sending.

Improvements:

- Securely delete records from the database, and vacuum it at launch when free pages exceed 25%.
- Prune log files older than 7 days (adjustable in the settings file).

## [0.9.0] - 2026-10-31

New features:

- Split stories into chapters manually with the `/chapter TITLE` command in the prompt line.
- Pin important messages in the messages list to have them always sent as is, even after their scene
  is summarized.
- Word counts in the stories list and the info window.

Improvements:

- The context preview displays the structure of what is sent to the model and where each piece comes
  from: a message, a summary, a card and so on.
- Revert accidental undos and regenerations, one after another back to the last new message, with
  a button in the web interface or Ctrl+Y in the terminal.
- See undone and regenerated messages in the messages list (`h` in the terminal, a switch in the web
  interface) and resume or fork from any of them.
- Web interface: thinking blocks, notes and tool calls can be opened and closed; thinking starts
  closed.
- Terminal: `/set show_thinking on|off` turns printing the model's thinking as it streams on or off.

Renames and replacements:

- The `otaku web` command is renamed to `otaku serve`, with the former command staying as an
  alias.
- The `/web` command is replaced with `/set serve on|off`, and the web interface can now run
  alongside the terminal instead of blocking it.
- The `/bye` command is renamed to `/quit`, with the former command staying as an alias.

Installing and updating:

- Otaku can now also run in Docker.
- Daily check for updates on GitHub (can be turned off in `~/.otaku/configs/config.toml`).
- Uninstall command `otaku uninstall` that can also purge data.

## [0.8.0] - 2026-10-17

Characters library (in the web interface only for now; the terminal will follow in the next
releases).

The library works both ways:

- you can add cards to the library and start stories with them, or
- you can start a story from scratch, and after characters are extracted automatically from your
  story, you'll be able to create a card in the library from the character, or link to an existing
  card.

You can add pictures to the cards, and the main picture of each card can be sent to the LLM along
with the card, so the model knows what the character looks like.

## [0.7.0] - 2026-10-06

Story mode:

- Added in both the web interface and the terminal. In the web interface, choose the canvas layout;
  in the terminal, use the new `/set mode` command.
- In story mode, you write not in the prompt box but directly in the transcript, and the model
  continues when you press Enter. To add a new paragraph, press Ctrl+Enter (in the terminal, Ctrl+J
  if that doesn't work).

Web interface:

- Three transcript layouts: canvas, manuscript and chat. The canvas layout switches to story mode,
  the other two are alternative ways to structure the story in chat mode.
- Merge one character into another (in case lore extraction created a new character by mistake),
  as `/merge` already does in the terminal.

Web interface and terminal:

- How full the context is ("85% of 128K"), shown in both frontends after every turn and story
  switch.
- Integrated feedback and support requests — send one from the terminal (`/support`) or the web
  interface (the Help window).

General:

- Separate model for lore extraction. In both the terminal and the web interface, lore extraction
  can use a model other than the one you write with.
- A character the extractor made by mistake can be deleted, with their journals, in both
  frontends.
- Web search tool. Enable it in your story on the Tools tab, set an API key
  ([Tavily](https://app.tavily.com) or [Exa](https://dashboard.exa.ai/api-keys)) and the model can
  search the web.
- System info tool. When enabled, the model can ask for the current date, time, moon phase, etc.

In alpha:

- Text completion. Can be enabled by adding `text_template = "plain"` under the model's section in
  `~/.otaku/configs/models.toml`. When turned on, adds a fourth layout similar to the canvas, but
  the story is sent to the engine's OpenAI-compatible text completion endpoint.

## [0.6.0] - 2026-09-26

General:

- Vision. If the selected model supports vision, you can attach images to your messages — in the
  terminal after the `@` sign, with the paperclip button in the web interface.
- Story tools. A new tab is added to the story dossier, featuring four tools:
  - Questions — when turned on, the model will be instructed how to ask you a question. This also
    makes an assisted roleplay possible: instead of typing a prompt, you pick one of the suggested
    answers.
  - Assistant notes — the model will be instructed to keep private notes between turns, hidden
    unless you choose to see them. This can improve roleplay: the model carries its intentions from
    one turn to the next.
  - Story reminder (aka "Author's notes") — your own text, inserted near the end of the story at
    a depth you choose.
  - Shared reminder — the same but shared between stories.

Web interface:

- The import card action is moved from the main menu to the story dossier.

Backend:

- The banner displayed at the start is reworked and the mascot is replaced with a house mark.

License:

- Changed from MIT to AGPL-3.0.

## [0.5.0] - 2026-09-17

Web interface:

- The web interface can now serve over HTTPS. Turn on `https` in
  `~/.otaku/configs/config.toml` and otaku generates a self-signed certificate, which you can
  also replace with your own if you need to. Browsers will show warnings about an untrusted
  certificate. That is unavoidable with a self-signed certificate, but the encryption is real —
  _you should turn it on if you run otaku over a public network_.
- The web interface can be password-protected — set the password in the same config file.
  _It's also a must if you run otaku over a public network_.
- Edit messages directly in the transcript by double-clicking them. Double-clicking to edit various
  fields now also works in the stories browser, but there, unlike in the transcript, not all fields
  can be edited — look for the edit button.
- Fixed a scrolling issue while an LLM response is streaming.

Mobile:

- The web interface has been optimized for mobile: removed unnecessary elements to free up space on
  screen.
- iPhone: the site can be added to the home screen to launch in full-screen mode. Open the site,
  tap Share → Add to Home Screen → Open as Web App → Add.
- Android and iPad: added a full-screen button.
- Enter starts a new line; the Send button sends.

Backend:

- The providers layer is rewritten from scratch. Models report how their thinking is set — a
  ladder of efforts, an on/off switch, or a budget in tokens — and what else they can do (vision,
  audio, etc.).
- Three more sampling parameters: `top_k`, `min_p` and `repetition_penalty`. Since supported
  parameters vary per provider, the UI shows and lets you edit supported parameters only.
- The thinking level is set at the model level now, not globally as before. The UI shows and lets
  you choose only what the current model takes: its levels, `off`/`on` where it only switches, and
  a number of tokens where the engine holds a thinking budget (0 = off).
- Provider API keys can be set in environment variables (e.g., `OPENROUTER_API_KEY`).
- llama.cpp's router mode: its models listed, loaded and unloaded from the picker.

## [0.4.3] - 2026-09-08

Bug fixes.

## [0.4.2] - 2026-09-06

Bug fixes.

## [0.4.1] - 2026-09-03

- A Generic OpenAI provider - any OpenAI-compatible server should work with it.
- The web interface gets a dark theme switch.

## [0.4.0] - 2026-09-02

- Added web interface: `otaku web` opens the same session in a browser — the second frontend, over
  the same stories, the same lore and the same commands.
- Added native Windows support (10 and 11, 64-bit only).
- The context builder is reworked from the ground up, after `docs/context_design.md`; the new
  `max_context` setting keeps the prompt inside the window models still handle well for roleplay.
- The lore browser in terminal (`/lore`, `/cast`) is reworked to include the system message and
  the story messages.
- Prompt caching for OpenRouter.
- Sound notifications.
- A second, longer sample story.

## [0.3.0] - 2026-08-17

- New feature: character card import with the `/card` command.
- Commands `/me` and `/you` suggest and autocorrect cast names.
- New commands available mid-prompt only: `/ooc` and `/cue`, both hinting the LLM — `/ooc`
  introduces a standing note, `/cue` a one-time steer that the LLM won't see later.
- The browsers (`/stories`, `/lore`, `/model`) follow the terminal theme.
- Commands get highlighted.

## [0.2.2] - 2026-08-08

- New providers: OpenRouter and NanoGPT (cloud), llama.cpp and LM Studio (local); the prompt for
  cloud providers is `$` instead of `>`.
- Numerous UI improvements, including:
  - dialogue coloring;
  - undo erases the taken-back exchange from the screen;
  - regenerate erases the old reply and streams the new one in its place;
  - a rule drawn across the screen wherever the played story breaks;
  - providers configurable directly in the model picker (`/model` or Ctrl+O);
  - `/system` accepting a file in addition to text input.
- New commands: `/clear`, `/last`, `/balance`; command `/rename` renamed to `/title`.
- New CLI command: `otaku update`.

## [0.2.1] - 2026-08-01

Packaging only — no functional changes.

- The required Python version is now 3.11, down from 3.14.
- Dependency bounds updated.

## [0.2.0] - 2026-08-01

Ground-up rewrite as a roleplay terminal client: chats are stories that can be branched from any
message, a background pass extracts lore from played messages — scenes, characters, journals —
and the context sent to the model keeps the opening and the recent tail verbatim with scene
summaries in between.

## [0.1.1] - 2026-07-06

Initial public release.
