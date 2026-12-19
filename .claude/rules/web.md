---
paths:
  - "otaku/web/**/*"
  - "demo/**/*"
  - "scenarios/web/**/*"
  - "otaku/cli.py"
  - "otaku/backend/app/thread.py"
---

# The web

The web package's layout is `docs/code_structure.md`'s ("The web"), and
the mechanics are in its module docstrings; what follows spans its
modules, the page and the demo, held by `scenarios/web`.

## The one thread

ONE THREAD owns the app, and it is the backend's (`backend.app.thread`):
a handler runs each route as one unit on it (`App.run`) or calls a
`Hooks` callable (`web.server.base`), each safe from any thread, and a
reply's frames are written on the handler's own thread as the events are
handed across. A row marked `unqueued` (`web.api.request`) runs on the
handler's own thread: its verb is `any_thread` and slow on purpose — a
recording being written down, a card written from its pictures, its
portrait drawn from its text, a card read from its file or fetched from
a link, the providers asked for their models, whose store steps hop onto
the app's thread themselves (`App.run`) — so nothing waits behind it. The METHOD is the lane (`web.server`): a route
is a GET exactly when its call only reads, since a read is answered
between a reply's frames and while the model is silent, and the page sends every
read as a GET (`js/api/http.js`) — a read filed as a POST would queue
behind a reply and leave every screen dead while the model talks.

## Text that stays keeps its place — VERY IMPORTANT

**This rule is never broken, and every change to the page is checked
against it.** Once the transcript's text is drawn, some of it may be
cleared — an undo, a regenerate — but the text that stays keeps its
position: it moves neither down nor up. It moves up only as the reader
at the end is carried along by what is added below it (`follow`); the
one exception is the reader opening a block (`openable`), which pushes
what stands under it down. A change that shortens the flow — a caret
taken off a row of its own, a block giving way to a shorter one, a turn
taken off — holds the space it gave up (`transcript.holdSpace`) until
what comes next grows into it. Every streamed event is drawn inside it
(`draw`), and so are an undo (`takeBack`), a regenerate's start and a
landing (`endTurn`); a new change to the flow outside those goes
through it too.

## The HTTP conventions

- **No request leans on another**: the server keeps nothing between
  two. A two-step exchange sends everything again — a card vetted with
  `?validate_only=true`, then imported by the same request; a card link
  vetted answers the file it fetched, which the import sends as a
  card file, so no site is asked twice — and work that outlives its
  request is the backend's, polled by a read.
- **The reader's content is never cached**: every answer under
  `/api/` — a JSON answer, a refusal, a picture, a drawing's picture so
  far — and the reader's own files (`custom.css`, their typefaces) go
  out `no-store` (`assets.NO_STORE`), the server's senders' default
  (`base._send`, the streams), which no answer of the interface can
  change (`Blob` has no say). A story, its pictures included, is never
  left in a browser's cache, whatever the store's encryption; a page
  that must see bytes that changed under one path asks at an address of
  its own (the illustrator's preview), since a page keeps an image it
  has shown by its address. The page's own document, stylesheet and
  scripts are `no-store` too, so an edit shows. The third-party files
  it carries — its typefaces, what it vendors — ARE cached, a year
  (`assets.IMMUTABLE`), named so by the asset table alone.
- **A picture rides the play body** as `files: [{name, data}]`, base64
  with no type: the backend sniffs it from the bytes.
- **A row id in a path is digits** (`server._NUMERIC`), so a page that
  lost its story cannot address one. The page's side: the story it
  holds may be null (`held.js`), so a call site guards before building a
  path inside a story and says the backend's sentence, copied.
- **The refusal statuses are one set**, kept in `base._status_of` and
  `_outcome`, `http.js`'s `OUTCOMES`, `api.yaml` and the demo: a new
  `Refused` kind changes all of them.
- **A refusal and a fault are told apart by `detail` alone**: under
  404/409/412/422/502 a sentence is shown and none means a fault; a 401
  with a sentence is a wrong password, without one a sign-in. So a 404
  fault and the credential guard's 401 never carry a `detail`.
- **A port outside 1–65535 never reaches the bind**, whichever source
  names it: the file's is clamped at load (`settings.config`),
  `OTAKU_WEB_PORT`'s is passed over (`settings.services.get_web_settings`)
  and the launch says so, and `serve --port` refuses one outright — the
  address is printed before the bind. `serve --host` (`--any-host` for
  `0.0.0.0`) and `--port` set those two variables for their run
  (`otaku.envvars`), so every reader of the address agrees.
- **`web/` in otaku's home folder** (`custom.css`, `fonts/`) is the reader's
  alone, never written by the app; the `--otk-*` tokens and documented
  hooks are a public contract (`docs/web_tokens.md`), a rename a
  breaking change.
- **A file added under `otaku/web/static/`** while otaku runs is served
  only after a restart (the asset table is listed at import); an edit
  needs none.
- **What the page vendors** lives in `static/vendor/<name>-<version>/`,
  unmodified, beside a LICENSE saying where it came from; the asset
  table lists its modules, WebAssembly and models and lets the browser
  keep them, so a new version is a new folder. Loaded where it is used,
  never at the page's load.
- **A picture's face is the page's** (`js/kit/faces.js`): the terminal
  shows no pictures, so where a face stands is found here, by the
  vendored anime face detector on onnxruntime-web — drawn faces and
  photographed alike — and never asked of the backend. It runs on the
  page's own thread, so it is asked only once the page is idle, the
  picture drawn whole meanwhile, and what it found is kept in the
  browser by the picture's file (`play/state.js`), which never changes:
  a page opened again loads no detector for a picture it has seen.
- **`otaku/web/api.yaml`** is updated by any change to `ROUTES`,
  `STREAMS` or a path the server holds, in the same commit, its
  `info.version` set to the app version the surface last changed in;
  `tests/test_architecture.py` holds the spec against the tables, path
  and method. Its schemas (`components.schemas`) stay in alphabetical
  order, a new one placed where its name falls.

## The demos

`demo/web/` MIMICS the page exactly: it is the REAL page with the API
faked in the visitor's browser, so every answer it gives must have the
same SHAPE as the product's — the same fields, the same nulls where a
value is absent, the same status codes and headers (the `ETag` a story's
answers carry, the 412 and 428 its head answers with), the same
refusals, and paths matched the same way (a row id is digits). A field
the product dropped must go; a field it added must arrive. Where the
demo cannot do a thing at all, it says so honestly and points at the
install — but it says it in the product's shape, never a different one.
Checking it is mechanical: capture the real answers over a throwaway
app, ask the demo for the same paths, and diff the structures.

The demos are built for the release's pictures and published nowhere.
"Rebuild the demos" means the fixtures regenerated
(`demo/capture_fixtures_web.py`) and both built into a folder outside this
repo (`demo/build_web.sh`, `demo/build_terminal.sh`) — never a build into
this repo, whose `dist/` holds distribution files alone.
