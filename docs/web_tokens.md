# otaku web — the token contract

Every colour and every typeface the interface uses is a custom property on
`:root` in `app.css`, and so is every size in the scale below. What this page
does not list — title cuts, the tabs, tracking, one-off lengths — is the
design's own, hard-coded on purpose, and no theme's business.

**A theme is a list of token overrides and nothing else.** Put them in
`web/custom.css` in otaku's home folder, which loads last and wins. Override
`--otk-paper` and the page, every panel, every docket, every dialog and every
field change together — there is no second place where paper is defined.

Names are a contract. Nothing here is ever renamed; a rename is a breaking
change for anybody's `custom.css`. The contract is the tokens on this page
plus the hooks under **State you can style** — every other class and
attribute in the markup is internal and may change in any release, so a
stylesheet that reaches past the contract accepts the breakage itself.

## Ground

| Token | Used by |
|---|---|
| `--otk-desk` | the surface the page lies on |
| `--otk-spine-bg` | the app's vertical left rail |
| `--otk-paper` | the page, panels, dockets, dialogs, filters |
| `--otk-well` | the inside of an editable field |
| `--otk-edit-bg` | that field's ground while the caret is in it |
| `--otk-band` | panel footers, the composer, index rails |

## Ink

| Token | Used by |
|---|---|
| `--otk-ink` | titles, the primary button, hard rules |
| `--otk-body` | running prose, list rows |
| `--otk-muted` | labels, secondary text |
| `--otk-faint` | read-only values, hints, absent values, a line's words with the model (`.otk-ooc`) |

## Rules

| Token | Used by |
|---|---|
| `--otk-line` | panel edges, button borders, hard rules |
| `--otk-line-soft` | rules inside paper |
| `--otk-hair` | every rule width — there is only one |
| `--otk-mark` | the selection rule on a row, the active tab |
| `--otk-rule-w` | the accent rule of a panel title |

## Accent and status

| Token | Used by |
|---|---|
| `--otk-accent` | title rules, selection marks, the caret |
| `--otk-accent-ink` | accent used as text: links, rubrics, tokens, a chapter's number and its big initial |
| `--otk-accent-tint` | the ground of a selected row |
| `--otk-ok` | answering, resident, loaded |
| `--otk-danger` | delete, stop, refusals and failures — nothing else |
| `--otk-danger-tint` | the ground of a window's foot holding an error |
| `--otk-danger-flash` | the one flash of that ground as the error arrives |
| `--otk-transcribe` | the dictation level's bars while speech is being transcribed |
| `--otk-chat-story` | the rule on the story's side in the chat layout |
| `--otk-chat-you` | the rule on the reader's side in the chat layout |

The mark — the tile atop the spine, and the tab icon — is a picture, not
a token: retheming the accent leaves both as they are. A favicon is
markup, so `index.html` carries the tab's tile (and a grey square for a
stopped otaku), out of a stylesheet's reach.

## The request's bands

The context panel draws the request in bands, each part where it comes
from: a hue for each kind of text sent besides the story's own lines, and
the summary in a grey fold.

| Token | Used by |
|---|---|
| `--otk-system-bg` / `--otk-system-line` / `--otk-system-ink` | the system message's band: its ground, its dotted edges, its gutter word and rubrics |
| `--otk-card-bg` / `--otk-card-line` / `--otk-card-ink` | a character card's band |
| `--otk-inject-bg` / `--otk-inject-line` / `--otk-inject-ink` | an injection's band: a text sent besides the story |
| `--otk-pinned-bg` / `--otk-pinned-line` / `--otk-pinned-ink` | the band of the pinned messages one header heads |
| `--otk-summary-bg` | the ground of the summary's fold |

## Typefaces of your own

Put a `.woff2` (or `.woff`, `.ttf`, `.otf`) in `web/fonts/` beside your
`custom.css` in otaku's home folder, and ask for it under `/web-fonts/`:

```css
@font-face {
  font-family: 'Mine';
  src: url('/web-fonts/Mine.woff2') format('woff2');
  font-display: swap;
}
:root { --otk-font-prose: 'Mine', Georgia, serif; }
```

The prefix is its own so a file of yours can never shadow one of otaku's.
Three families carry the page — see below — and each is a token, so one
line re-voices everything set in it.

## Prose marks

What the MODEL writes into a reply, as against what the page draws.

| Token | Used by |
|---|---|
| `--otk-em` | `*emphasis*` — italic; `inherit`, so no colour of its own |
| `--otk-strong` | `**weight**` — likewise `inherit` |
| `--otk-strong-weight` | how heavy that is; `600` is a real cut of the prose face |

The marks are the TEXT, only italic or heavy. They take no accent: a
stage direction is the commonest thing in a roleplay reply, and
colouring every one of them would leave the page shouting — the accent
belongs to what the PAGE says, its links, labels and rubrics.

Inheriting is also what keeps a spoken line whole: emphasis inside a
quote takes the spoken colour, because it is still someone talking. Set
one of these to a real colour and it applies wherever the mark does.

`` `code` `` takes `--otk-font-mono` and nothing else.

The guide a reply's `[[guide]]` paragraph stands for is the page's own
text, drawn as the reply's prose is, its links underlined
(`.otk-guide__link`, an `a` with `data-command`, and `data-place` for a
Models tab), each opening its window. The book leaves it out.

## Dialogue

| Token | Used by |
|---|---|
| `--otk-dialogue` | spoken lines — quoted speech, wherever it is read |
| `--otk-dialogue-weight` | their weight; `inherit` leaves them at the prose's |

Speech has a colour of its own rather than sharing the accent, because
recolouring it should not recolour every link and rubric on the page.
Two lines give the whole transcript a different voice:

```css
:root { --otk-dialogue: #2f5fa8; --otk-dialogue-weight: 600; }
```

Spoken lines are UPRIGHT: the quotation marks already mark them as
speech, and italic is the model's own `*emphasis*`, which is a different
thing. There is no token for that — a stylesheet that wants its dialogue
slanted sets `font-style` on `.otk-quote, .otk-prose--dialogue` itself.

Emphasis inside prose (`*like this*`) is not speech: it takes whatever
colour it stands in, so inside a quote it is spoken too.

One accent. The primary button is **ink, not accent** — a stamp, not a
highlight. Colour is never the only signal, so an override cannot break
meaning: a selected row carries an accent rule as well as its tint, and a
dimmed one carries a word, a dashed border or a `read only` flag.

## Three voices, one job each

| Token | Default | Rule |
|---|---|---|
| `--otk-font-prose` | `'Newsreader', 'Literata', Georgia, serif` | anything read as a sentence |
| `--otk-font-display` | `'Archivo', 'IBM Plex Sans', system-ui, sans-serif` | names, titles, every control |
| `--otk-font-mono` | `'IBM Plex Mono', ui-monospace, monospace` | anything the machine produced |

The test: *could a person have written it?* prose. *Is it a name or something
you press?* display. *Did the machine produce it?* mono.

All faces are bundled; nothing is fetched from a font service. Name your own
first in the stack and keep the rest, and the bundled faces stay as the
fallback — CSS falls back **per glyph**, so a face that lacks a script loses
only that script.

## Type scale

| Token | Used by |
|---|---|
| `--otk-size-display` | a reading column's own title |
| `--otk-size-title` | the subject of a panel |
| `--otk-size-head` | a group head (provider, scene) |
| `--otk-size-page` | the story |
| `--otk-size-lead` | panel ledes, margin prose, the composer |
| `--otk-size-read` | long prose inside a panel |
| `--otk-size-row` | a list row |
| `--otk-size-note` | notes, captions, choices |
| `--otk-size-ui` | **every** button |
| `--otk-size-mono` | fields, filters, model names |
| `--otk-size-aside` | a line under a value: an agent's status detail, a list's "e.g." |
| `--otk-size-mono-sm` | facts, urls, ids |
| `--otk-size-small` | counts |
| `--otk-size-label` | a section eyebrow, a chapter's number |
| `--otk-size-foot` | panel footers |
| `--otk-size-tag` | kind tags, the turn rubric |

Leading: `--otk-leading-page` · `--otk-leading-read` · `--otk-leading-row`.
Tracking: `--otk-track-eyebrow` (panel title) · `--otk-track-label` (section) ·
`--otk-track-foot` (footers) · `--otk-track-tag`.

`--otk-row-h` is a list row's height, declared rather than left to whatever
fills it: every cell states `--otk-leading-row` and the row states this floor,
so a list of mixed scripts does not ripple. Raise both together.

## Boxes

| Token | Rule |
|---|---|
| `--otk-radius` | `0px` — print discipline: nothing is rounded except dots |
| `--otk-btn-pad` | one box for every button |
| `--otk-field-pad` | fields and filters |
| `--otk-panel-pad` | the gutter of every panel |
| `--otk-page-pad` | the page's own margin |
| `--otk-dialog-pad` | every dialog; one that ends in its foot keeps 14px under it, as a docket does |
| `--otk-col-lamp` | the resident / answering lamp gutter |
| `--otk-col-size` | a model's size column |
| `--otk-col-count` | a count column |
| `--otk-col-messages` | a story's message count, "1234 msg" |
| `--otk-col-ago` | a "2h" column |
| `--otk-reader-w` | the right pane, identical in every lens |
| `--otk-measure` | a reading line, wherever prose is set |
| `--otk-premise-w` | the premise measure |
| `--otk-sv-mark` | the square that marks a value changed since the state before |

## Shell and the panel ladder

| Token | Used by |
|---|---|
| `--otk-spine-w` | the vertical app rail |
| `--otk-rail-w` | the contents |
| `--otk-page-max` | the page's measure |
| `--otk-panel-wide` | models: list plus detail |
| `--otk-panel-story` | stories and a story: one box, so neither resizes into the other |
| `--otk-panel-read` | context: one reading column |
| `--otk-dialog-w` | every dialog |
| `--otk-docket-w` | a slip's width; `.otk-docket--narrow` and `--wide` re-set it |
| `--otk-docket-h` | the height of the one slip that is torn to a set length |

## Motion

| Token | Used by |
|---|---|
| `--otk-revert-hold` | how long Revert, the first of the composer's verbs, waits before it fades (10s) |
| `--otk-revert-fade` | how long it takes to fade (0.8s) |

## Scrollbars

The app styles its own, so a list edge stays a hairline instead of picking up
the platform's chrome.

| Token | Used by |
|---|---|
| `--otk-scrollbar-w` | the track width |
| `--otk-scrollbar-thumb` | the thumb — ink-family, so it reads as drawn |
| `--otk-scrollbar-track` | the channel it runs in |

`--otk-scrollbar-w` reaches only a browser that lacks `scrollbar-color`:
the standard `scrollbar-width`/`scrollbar-color` pair is what every
current browser is given, and `thin` is its own width. The two colour
tokens reach both. The gutter a scrollbar takes is measured by the app
and set on `.otk-page` as `--otk-gutter` (none for an overlay
scrollbar): the transcript and the full state take it out of their right
margin, so their text stands as far from both edges as the running
head's and the state line's.

## Depth

`--otk-shadow-page` · `--otk-shadow-panel` · `--otk-shadow-slip` ·
`--otk-scrim` · `--otk-scrim-blur`.

## Dark theme

The page follows the OS (`prefers-color-scheme`) until the switch at the
spine's foot (`[data-theme-switch]`, `role="switch"`) is first clicked;
`data-theme="dark"` or `"light"` on `<html>` pins it either way, and a click
sets one of the two, nothing else. The knob shows the theme in force — the
pin, or what the OS chose while there is none — and the pin is kept in the
browser's own storage under `otaku-theme` — per browser, never in the state
dir. A dark theme is the same token names overridden and nothing more —
`custom.css` outranks all three.

## State you can style

A token override reaches every element at once. To reach one state of one
thing, write a rule against the hooks below: state lives in attributes, not
in classes, so a stylesheet can name it the same way the scripts do.

| Hook | On | Meaning |
|---|---|---|
| `aria-selected="true"` | `.otk-row`, `.otk-tab`, `.otk-index__item`, `.otk-prefix`, `.otk-jstory` | the current one; on a card, the story whose journals are shown |
| `aria-checked="true"` / `"false"` | `.otk-choice`, `.otk-switch`, `.otk-toggle`, `.otk-tick` | the one in force; a switch on or off; a card picked for a story |
| `aria-pressed="true"` | `.otk-mode`, `.otk-seg__btn` | the layout in force; how Characters shows its cards |
| `aria-disabled="true"` | `.otk-btn`, `.otk-mode`, `.otk-lightbox__arrow`, `.otk-pick__row` | out of reach for now; in Add a character, a card the story has already ("already in"), or one with no text yet ("empty card") |
| `data-nopic` | `.otk-pick__preview` | Add a character: the card picked has no picture, its portrait's frame left empty |
| `inert` | the composer's box, its verbs but the microphone, `.otk-attach`, `.otk-prefixes`, `[data-prefixes]` | out of reach while dictation listens; the box and the verbs read as disabled |
| `inert` | `.otk-illbtn`, Send (`[data-send]`); Regen and Undo (`[data-turn]`), `.otk-revert` | out of reach while a picture is being made: the picture button and Send always, the last exchange's verbs where the picture is of its reply |
| `aria-current="true"` | `.otk-spine__dot`, `.otk-pics__thumb` | the lit one of the spine's dots; the picture of a card shown large |
| `data-now` / `data-edge` | `.otk-tile__pips > i`, `.otk-plate__pips > i` | a picture's pips at its foot, one for each of a card's pictures (`.otk-tile`) or a message's illustrations (`.otk-plate`), five at most, sliding: the one shown lit, an end one shrunk where more lie beyond it; none for one picture alone or while a picture is being drawn |
| `disabled` | `.otk-tile__step` | a card's picture stepped to its end that way — the steps ink discs at its sides as an illustration's (`.otk-plate__step`), shown on hover or focus in the gallery (always on touch) and always in a card's window, the delete (`.otk-tile__del`) a disc in its corner; the tick (`.otk-tick`) a disc at the foot, accent when ticked, an unticked one seen only on hover until a card is ticked |
| `hidden` | any pane or menu | not mounted |
| `hidden` | `.otk-revert` | Revert is not offered: shown after an Undo or a Regen while there is something to take back, never while a reply is arriving; once shown it waits `--otk-revert-hold`, fades over `--otk-revert-fade`, and the app sets `hidden` on `animationend` — hover or focus holds it |
| `hidden` | `.otk-mic-btn` | the microphone is not offered: no model is saved for dictation |
| `hidden` | `.otk-illpick` | the picture button is not offered: the story's illustrator is off, no model is in use, its engine cannot draw, or no reply stands at its head |
| `data-shape="wide"` / `"square"` / `"tall"` | `.otk-illpick` | the shape the picture button draws in, its frame drawn so (`.otk-illbtn`'s rect): the story's own, else the one its newest reply's pictures keep. A click draws; holding it (mouse or finger), right-click or ArrowUp raises the picker (`data-open`), the button faded, a click on it then only putting the picker away |
| `data-open` | `.otk-illpick` | the shape picker is up over the picture button (`.otk-illpick__pop`): three undrawn plates at one height (`.otk-illpick__opt`, `data-ill-shape`, the one in force `aria-pressed="true"`), the others `disabled` where the newest reply's pictures keep a shape; letting go of a hold over one, or clicking it, draws in it, the story's shape from then on; Esc or a click elsewhere puts it away |
| `aria-busy="true"` | `.otk-illbtn` | a picture is being written or drawn for the story: the button faint, out of reach |
| `data-shape="wide"` / `"square"` / `"tall"` | `.otk-plate` | the shape its pictures are drawn in (`.otk-plate__pic`'s ratio: 16:9, 1:1, 3:4), the same width each, a square or a tall one taller; a message's pictures share one, and a plate keeps it |
| `data-many="true"` / `"false"` | `.otk-plate` | the message has several pictures: the steps inside the picture (`.otk-plate__step`, ink discs, `disabled` and faded at either end) stand there always, and the count in the caption (`.otk-plate__count`) shows; the pencil and the cross in its corner (`.otk-plate__corner`, smaller discs, the cross red under the pointer) show as the pointer rests on the picture — always, without a pointer — whatever the count |
| `.otk-plate__print` | `.otk-plate` | the pile's other pictures, as loose prints of hatched paper under the one shown: those before it on the left, those after on the right, every one of them, the nearest on top; each tilted 0.5°–1.7° and sticking out 3–9px, both from its picture's id, so it lies where it fell as the reader steps through, shortened so no corner leaves the picture's height (`plates.layPrints`); the picture keeps its size, the prints reaching past the column; never clicked |
| `data-drawing="true"` | `.otk-plate` | the picture on top is being made: a dashed well with what is being done — "prompting", then "drawing" (`.otk-plate__phase`) with the engine's step of how many once it says (`.otk-plate__steps`, "3 of 8 · ") — and one time across both (`.otk-plate__time`), the picture so far once the engine sends one (`.otk-plate__preview`), under a paper veil with the status in ink on it, and a creeping accent rule (`.otk-plate__creep`, its dashes its `::before`, slid by `otk-creep-slide`); the corner and the verbs give way to stop (`.otk-plate__verb--stop`), which leaves it cancelled (`data-cancelled`) |
| `data-cancelled="true"` | `.otk-plate` | the picture on top was stopped while it was made: its well stays, still, the label in its middle (`.otk-plate__label`) reading "cancelled", the picture so far gone, and its caption as it read while it was made, the stop verb (`.otk-plate__verb--stop`) — "stopping…", disabled, from the click until the stop lands — then reading redraw, which asks the stopped job again; it stays until the plate is drawn again — the next picture asked, or the page reloaded |
| `data-failed="true"` | `.otk-plate` | the picture on top could not be made: its well stays, still, the backend's sentence saying why (`.otk-plate__failure`) in place of the time, and its caption as it read while it was made, the stop verb reading retry, which asks the failed job again — the line under a plate is the same whatever became of the picture; it stays until the plate is drawn again — the next picture asked, or the page reloaded |
| `data-prompting="true"` | `.otk-plate` | the picture turned over to the prompt it was drawn from (`.otk-plate__back`, its box `.otk-plate__prompt`): redraw (`.otk-plate__verb--go`) adds a picture drawn from it as edited, cancel or Esc turns it back |
| `disabled` | `.otk-plate__verb` | on every plate while a picture is being made: redraw, the box's redraw, and the verb of one stopped or failed — stop stays |
| `data-plate` | `.otk-lightbox` | opened from a plate: the frame wider, for a scene's wide picture, and the foot as any picture's — the count, the measure, the picture in a tab of its own — with the picture's caption (`.otk-lightbox__title`) after them, cut where too long; on a phone the caption a row of its own above them, and the measure its width and height alone (the bytes, `.otk-lightbox__bytes`, left out) |
| `data-filled` | `.otk-lightbox` | opened from a plate: the frame cut to the plate's ratio and every picture filling it, enlarged where it is smaller and a sliver of one of another ratio trimmed, as on the plate — no band beside any |
| `data-about` | `.otk-spine__mark` | the mark, a button: opens About (`.otk-about`), a title page — the name (`.otk-about__name`) and what it is (`.otk-about__tag`), a row each for the version and the day it was released (`.otk-about__row`), the links (`.otk-about__verb`) and the colophon (`.otk-about__colophon`) |
| `data-book` | `.otk-bookbtn` | Read as a book, in the contents: shown while the story held has a message; opens the book (`.otk-book`) |
| `data-mode="spread"` / `"single"` | `.otk-book` | the story read as a book over the whole window: two pages side by side (`.otk-book-page--l`, `--r`), or one on a narrow window; pages turn by keys, wheel, click or drag, the leaf (`.otk-book-leaf`) carrying the page turned; a page's parts are its running head (`.otk-book-head`), its words (`.otk-book-body`) and its number (`.otk-book-folio`) |
| `data-theme="dark"` / `"light"` | `.otk-book` | the book's own dark or light, kept in the browser; absent, the app's |
| `aria-pressed="false"` | `.otk-book-bar__verb` | the reader's turns left out of the book (`.otk-book-you`, a turn set off in italic); the book flows again without them |
| `data-discarded="shown"` / `"hidden"` | `.otk-col--messages` | the list also shows the discarded turns — undone, or replaced by a regen — as `.otk-row--discarded` rows, faint and unnumbered, after the turn they leave from |
| `data-open="true"` | `.otk-call` | the notes, a tool turn or a reply's thinking shows its text under its label; its toggle (`.otk-call__toggle`) reads "hide" and carries `aria-expanded="true"` |
| `data-popup="/model"` | a `<dialog>` | which command opens it |
| `data-theme="dark"` / `"light"` | `<html>` | the token set pinned; absent, the OS decides |
| `data-booting` | `<html>` | the shell unseen until the page knows whether a sign-in comes first |
| `data-transcript="canvas"` / `"manuscript"` / `"chat"` | `.otk-transcript` | which of the three layouts the same turns are read in |
| `data-completion="chat"` / `"text"` | `.otk-app` | the wire the next request goes over; over the text wire the flow shows no picture tiles |
| `data-layout="canvas"` / `"manuscript"` / `"chat"` | `.otk-app` | the look the open story is drawn in; on the canvas the story is typed in at its end, the composer standing below |
| `data-dictating="true"` | `.otk-composer` | listening: `.otk-dictation` — a level of nine bars, a band of the voice's pitch each, low to high, scaled about its middle by how loud its band is, and the elapsed time — stands at the end of the writing line, which keeps what was typed; the microphone (`.otk-mic-btn`) is `.is-recording`, and the rest of the composer `inert` |
| `data-dictating="transcribing"` | `.otk-composer` | after listening stops, until the text arrives: in the same place the level's nine bars turn `--otk-transcribe` grey, flat, with a single peak travelling across them left to right (`@keyframes otk-scan`), the recording's length beside them; then the attribute goes and the text is added after what was typed |
| `data-busy` | `.otk-cardact` | one of a card's actions under its picture is running — `data-cardact="draw"`, a portrait drawn from the card, or `"write"`, the card written from its pictures: its verb reads cancel at the same width (`.otk-swap`, its `__idle` and `__busy` captions), the run's time (`.otk-cardact__time`) shows at the right, what else the row holds — the drawing model (`.otk-cardact__engine`), the versions (`.otk-cardact__steps`), the language (`.otk-cardact__langs`) — gives way, and a segment sweeps along its rule (`.otk-cardact__rule`, `otk-sweep`) |
| `data-busy` | `.otk-pics` | a card's portrait is being drawn from its text: a pending thumbnail (`.otk-pics__pending`) holds the new picture's place, a segment sweeping along its foot (`otk-sweep`) |
| `data-drawing` | `.otk-pics__main` | the place of the portrait being drawn shown large, from the moment it is asked for: "drawing · " and its time (`.otk-pics__time`) in the middle of the well (`.otk-pics__drawing`), as an illustration being drawn shows, the steps and delete away; its thumbnail (`.otk-pics__pending`, `aria-current`) shows it again once another picture is picked |
| `data-playing` | `.otk-app` | a reply is arriving; the layout glyphs are inert meanwhile |
| `data-open="true"` | `.otk-rail` | the contents, on a narrow window |
| `data-view="list"` / `"small"` / `"mid"` / `"large"` | `.otk-chars` | Characters as rows, or as pictures at one of three tile sizes |
| `data-unlinked="open"` / `"closed"` | `.otk-chars` | the stories' unlinked characters beside the cards, or folded to a strip |
| `data-editing` | `.otk-edit` | the field editor is open |
| `data-lang` on `.otk-split`; `aria-checked` on `.otk-langs__opt`; `data-up` on `.otk-langs` | a card's actions | the language a card is written in, its code (`.otk-cardact__lang`, `aria-expanded`) opening the menu of languages, the one in force ticked, the browser's own at the top where it is none of the menu's, a pick writing at once; the menus open over the window, and `data-up` where one opens upward, the window having no room below |
| `data-format` on `.otk-split--export`; `aria-checked` on `.otk-langs__opt`; `data-up` on `.otk-langs` | a card window's foot | the format a card is exported in, its code beside Export; the arrow (`.otk-split__menu`, `aria-expanded`) opens the formats, the one in force ticked; `data-up` where the menu opens upward |
| `data-state="reading"` / `"ready"` / `"similar"` / `"duplicate"` / `"refused"` / `"added"` | `.otk-imp__row` | Import cards: a file or link being read; ready to add; similar to a card Characters has, skipped until brought back, then added beside it (why, in the state's tooltip); already in Characters, skipped; refused, the reason in its state; added, after Import — Import (`[data-import]`) carries `aria-disabled="true"` while no row is ready or similar |
| `data-skipped` | `.otk-imp__row` | Import cards: a row the reader skipped, faint, its cross (`.otk-imp__remove`) turned a plus that brings it back; not imported |
| `contenteditable="true"` | `.otk-imp__name` | Import cards: a row's name open for typing, its pen (`.otk-imp__rename`) after it; Enter or leaving it keeps the name, Esc puts it back |
| `aria-expanded="true"` | `.otk-sites__toggle` | a link field's supported sites open: the list (`.otk-sites`, a popover over the dialog, `:popover-open`) under the toggle, one `.otk-sites__row` per site before its note — its name (`.otk-sites__name`) and its hosts (`.otk-sites__domain`); a second press, a click outside it, Esc, a scroll or a resize closes it |
| `data-level="1"` … `"6"` | `.otk-md__heading` | a card's field read as Markdown (`.otk-md`): a heading, by its number of `#` |
| `data-framing` / `data-framed` | `.otk-edit` / a turn in the canvas | a paragraph of several rows is open as one field: the editor holding it, and the rows standing aside for it |
| `data-join="inline"` / `"paragraph"` | a turn in the transcript; `.otk-tail` | how it joins the turn before it: as it stands, or after a blank line — what the canvas layout draws by; on the typing place, `"paragraph"` alone, where the line typed will open one |
| `data-blank` | `.otk-tail` | the canvas's typing place holds nothing yet, so it shows the caret where the line goes |
| `data-refused` | the composer's box | on the canvas, where the box stands disabled, it holds the refusal of the line typed in the story, in place of its placeholder |
| `data-on="false"` | `.otk-toolrow`, `.otk-toolpage` (an `.otk-feature`), `.otk-toolladder__chip`, `.otk-ag-margin` | the setting is off, on the Tools and Agents tabs: its index row's lamp an empty square, its page's sections stepping back, its chip on the ladder dotted — keeping its place; an agent's status lamp in the margin the empty square too |
| `.otk-ag-model`, `.otk-ag-model--inherit` | the Agents tab's margin | each model the agent asks, a slot: solid with its spec where it is its own; dashed, in words, while it asks the writing model or none is chosen. A slot that is a `button` opens Models at the agent's role, its arrow (`.otk-ag-model__go`) at the right; closing Models reads the margin again |
| `.otk-ag-link` | the extractor's page on the Agents tab | where it writes, each a way to the dossier's tab that shows it — what (`.otk-ag-link__what`), the tab's name and an arrow (`.otk-ag-link__where`) |
| `.otk-ag-st--idle` / `--running` / `--failed` | `.otk-ag-status` | the agent's state as a lamp beside its word — an empty ring, the accent blinking, a red square — its message under it (`.otk-ag-status__detail`, red for `.otk-ag-status--failed`); the extractor's, once it has read any, how far, in words (`.otk-ag-prog`) |
| `.otk-svdef`, `.otk-svdef--new` | the supervisor's page on the Agents tab | a tracker a box, taken away by its remove (`.otk-svdef__remove`); the dashed box at the end adds one, and the examples under the list (`.otk-svdef__egbtn`, after `.otk-svdef__eglbl`) add themselves on a click, each `hidden` while the list holds it |
| `aria-current="true"` | `.otk-toolruler__cell` | where the setting's text is sent, on its page's ruler; a place it may not take is `.otk-toolruler__cell--no`, a dash |
| `data-dragging` | `.otk-toolruler` | the mark is being dragged along the ruler, snapping to the places the setting may take |
| `aria-selected="true"` | `.otk-toolladder__chip` | the setting the page reads, on the ladder (`.otk-toolladder`: the request top to bottom, the system message to the last of the reader's messages, each setting on its rung) |
| `data-pinned="true"` / `"false"` | `.otk-row__id` in the messages list, `.otk-detail__pin` in its reader | the message is pinned: its number shows as a filled pin, as does the reader's pin; absent on a row that may not be pinned |
| `data-sv-state="shown"` / `"none"` | `.otk-svwrap` | the state as the story stood at the lowest message on screen, drawn — or none stands there yet, the line hidden. The line is asked for while the story has a supervisor, or, with it off, a state on its chain |
| `data-sv-drop="true"` / `"closing"` / `"false"` | `.otk-svwrap` | the full state is unfolded / folding back into the line's rule / folded. It opens from the rule both ways — over the short line and down over the transcript to the composer — its height set from the page. A pull hangs from each moving edge; the line's text, a pull or a face opens it, a face scrolled to that character; Esc or a click on the story folds it |
| `data-changed="true"` | a tracked value's wrapper (`[data-sv-key]`) in the full state | it differs from the state before: a square by its name (`.otk-sv-mark`) |
| `data-set="you"` | the same wrapper | the author edited it in this state: "edited" shows (`.otk-sv__by`, its word `.otk-sv__edited`); while its unit is open for editing its revert (`.otk-sv__verb--revert`) stands in the word's place, taking the edit back |
| `data-sv-edit` / `data-editing` | the scene, one world tracker, one character | a unit that edits as one: its edit verb opens all its values; a click outside it keeps what was typed, Esc or cancel gives it up |
| `data-arrived="true"` | `.otk-svface` | not on the stage of the state before: a square at its corner |
| `.otk-svface--none` / `.otk-sv__face--none` | a face | no card picture: the dashed frame |
| `data-supervisor="reading"` | `<body>` | a review is running: the state's lamp (`.otk-sv__lamp`) blinks accent |
| `aria-busy="true"` | `.otk-regen` (`[data-sv-regen]`), the full state's last line | the review it asked for, at the message the state shown was made at, is running: "regenerate" gives way to "regenerating", growing leftward, and typed full stops fill in past the margin; a click meanwhile does nothing |
| `data-kind="writing"` / `"dictation"` / `"drawing"` / `"settings"` | `.otk-panel__body--models` | the model picker: the kind of model the pressed role (`.otk-inuse__role[aria-pressed="true"]`) asks — writing, the extractor's and the supervisor's all `"writing"`; the illustrator's `"drawing"`, the providers' models of the drawing kind — or Settings, where every provider's url and key (`.otk-psets`) stand in the models' place |
| `data-group="local"` / `"drawing"` / `"generic"` / `"cloud"` | `.otk-pgrp` | the model picker's providers in their groups, in that order, one rule under each: the engines on this machine, those that only draw, the generic provider (any OpenAI-compatible address), the hosted services — those the pressed role lists alone. The group's name runs up `.otk-pgrp__spine` beside its rows, in its middle — its short form ("loc", "drw", "gen", "cld") where the whole word is longer than its rows — and stays in view while they scroll; each row's second line (`.otk-prov__sub`) is where it runs, its address's host and port, "loading" while it is asked, "not set up" without one |
| `data-searching="true"` | `.otk-models` | a search is typed: every provider's models of the kind, each provider's under its heading (`.otk-hits__head`), and under them who has not answered yet (`.otk-still`) |
| `data-detail-open` / `data-page="models"` | `.otk-panel__body--models` | on a narrow window, the model's detail stands as a page over the lists, its way back (`.otk-detail__back`) at its top; on a phone, a provider's models stand as a page after the providers |
| `.otk-dot--load` | `.otk-dot` | a provider still being asked, blinking |
| `.is-offline` | `.otk-app` | the server stopped answering |
| `.is-loaded` / `.is-dim` | `.otk-row` | a model resident in memory, or not |
| `.is-recording` | `.otk-mic-btn` | listening, until the next click, Enter or Esc; its capsule (`.otk-mic-btn__capsule`) filled in |
| `.is-resting` | `.otk-mic-btn` | just stopped: it keeps its ink under the pointer or the focus that stopped it, until either leaves |
| `.is-dragover` / `.is-filled` | `.otk-dropzone` | a file over a drop zone, and one dropped; Import cards' zone takes `.is-dragover` alone, its files being rows of its list |
| `.is-dragover` | `.otk-tile`, `.otk-charrow`, `.otk-pics` | a story character over a card or over new card, a card file over new card; pictures over a card's |
| `.is-dragging` | `.otk-pics__thumb`, `.otk-tile`, `.otk-charrow` | a card's picture, or a card, being moved to another place |
| `.is-out` | `.otk-editable` | a value outside its bounds, while typed |
| `.is-waiting` | `.otk-docket` | a report's slip with nothing to show yet |
| `.otk-generating--idle` | the generating block | the reply landed; the slot keeps its height |
| `.otk-status--working` / `--offline` / `--idle` | `.otk-status` | which of the three the one status line shows |
| `.otk-status--said` / `--error` | `.otk-status` | the sentence on it is news, or a refusal or a failure — an error, gone after thirty seconds |
| `.otk-panel__foot--error` / `.otk-docket__foot--error` / `.otk-dialog__foot--error` / `.otk-sheet__foot--error` | a window's foot | an error stands in it: one `.otk-alert` over its usual words, its ground flashed once and then tinted, until the foot says something else, the window closes, or thirty seconds pass |
