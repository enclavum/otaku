/* The input: what a submitted line becomes, and the prefix menu that
   offers the story's own typed openers.

   `submit` is the one door — Enter and the Send button both call it, so
   the button never has to synthesize a keystroke to reach the logic.

   Everything submitted here is STORY. The menu offers the story's own
   framing — the openers where a line begins, the inline words where the
   caret is mid-sentence — and nothing else: a command is a button, and
   the box has never been a place to type one.

   Pictures are staged beside the box and ride the line when it is sent —
   picked with the attach button, or pasted into the box from the
   clipboard. Nothing reaches otaku before Send: the tiles are the
   browser's own previews of the files, and the bytes go in the play
   body. The attach hint shows only while the model can see
   (`shell.showFacts`); whether a picture is taken is the backend's to
   refuse. */

import { api } from "./api/index.js";
import { midReply, playLine, run } from "./commands.js";
import { $, $$, element, encodeFile, pickFiles, setValue, span } from "./kit/dom.js";
import * as held from "./play/held.js";
import { drawTypedWith, isIllustrating, paintPickers } from "./play/plates.js";
import { rows as syntaxRows } from "./play/language.js";
import { settle, tell } from "./kit/status.js";
import { draftTail, focusTail, stopPlaying, tailHost, tailText } from "./play/transcript.js";

const composer = $(".otk-composer__input textarea");
const menu = $(".otk-prefixes");

/* The place a line is typed, as the prefix menu reads and writes it — the
   box, or the canvas's own end (`transcript.tailHost`): the text before
   the caret, whether what is typed is one line yet, the whole of it, the
   `count` characters before the caret replaced, and where the menu stands
   (null: where the stylesheet puts it, over the box). */
const box = {
  before: () => composer.value.slice(0, composer.selectionStart ?? composer.value.length),
  oneLine: () => !composer.value.includes("\n"),
  text: () => composer.value,
  replace(count, text) {
    const caret = composer.selectionStart ?? composer.value.length;
    setValue(composer, composer.value.slice(0, caret - count) + text + composer.value.slice(caret));
    composer.focus();
    const at = caret - count + text.length;
    composer.setSelectionRange(at, at);
  },
  anchor: () => null,
};
let place = box;
const attach = $(".otk-attach");

// HEIC named outright, or Safari converts an iPhone's picture to a JPEG
// twice the size on the way; the bytes decide at the far end.
const _PICTURES = "image/*,image/heic,image/heif,.heic,.heif";

/* The pictures staged for the next line: the file, and the object URL
   its tile shows — revoked when the tile goes, whichever way. */
const staged = [];

// A finger for a pointer means an on-screen keyboard — the test `app.js`
// makes before it focuses the box.
const _TOUCH = window.matchMedia("(pointer: coarse)");

/* What the menu says about each opener, and which half of the language
   it belongs to. A menu row has one line to say what a word DOES —
   `/help` is where the table's full sentence is read — so the caption is
   written here, short and lowercase. Keyed by the bare token, so the
   inline form of a word (`… /ooc`) reads the same as the opening one. */
const _MENU = {
  "/me": ["Take a turn", "your own action, narrated"],
  "/you": ["Take a turn", "speak to someone present"],
  "/ooc": ["Speak to the narrator", "a note, never played"],
  "/cue": ["Speak to the narrator", "steer the next reply"],
  // the caption matches the terminal's group label for /roll
  // (`terminal.commands.GROUP_LABELS["special"]`), so the two menus file it alike
  "/roll": ["Special", "roll real dice; the model narrates"],
  // the terminal's group label for /chapter (`terminal.commands.GROUP_LABELS["stories"]`)
  "/chapter": ["Stories", "add a new chapter"],
  // the terminal's group label for /draw (`terminal.commands.GROUP_LABELS["special"]`)
  "/draw": ["Special", "a picture from the provided prompt"],
};

/** The word itself, without the `… ` the table marks an inliner with: the
    menu only ever offers one of the two forms, so the mark says nothing a
    reader needs here. */
const _bare = (token) => token.replace(/^…\s*/, "");

let offered = [];
let picked = 0;

/* What has been sent from this box, newest last, and where the reader is
   in it. `at === null` means "not walking": the arrows walk only when
   there is nothing half-typed to lose, so a multi-line message keeps its
   own caret movement.

   The lines are the STORE's — the history the terminal prompt walks —
   primed at boot and recorded back, so a reload starts where it left. */
const history = [];
let at = null;

/** Put the caret back in the box. The page's resting state is a reader
    about to write, so every screen that closes hands the keys back to
    it — and a disabled box (otaku gone) is left alone. */
/** A line put in the box to be edited before it is sent — an option
    of the model's question, copied rather than picked. */
export function draft(line) {
  if (draftTail(line)) return; // the canvas is typed in where the story is
  setValue(composer, line);
  typed = composer.value;
  focusComposer();
}

export function focusComposer() {
  if (focusTail()) return; // the canvas is typed in where the story is
  // no scroll: the box is always on screen here, and a page embedding this
  // one (the site's demo) would be scrolled to it
  if (!composer.disabled) composer.focus({ preventScroll: true });
}

/** The store's recent lines, most recent first — called at every boot,
    because a restarted otaku may have played elsewhere since. */
export function primeHistory(lines) {
  history.length = 0;
  history.push(...[...lines].reverse());
  at = null;
}

/** What was said, added after what was typed — in the box, or at the
    canvas's own end where the story is typed in — set off from it by a
    space, and the caret after it. */
export function insertDictated(text) {
  const tail = tailHost();
  if (tail) {
    const before = tail.before();
    tail.replace(0, before && !/\s$/.test(before) ? ` ${text}` : text);
    return;
  }
  const typed = composer.value.replace(/\s*$/, "");
  setValue(composer, typed ? `${typed} ${text}` : text);
  focusComposer();
  composer.setSelectionRange(composer.value.length, composer.value.length);
}

/* While what was said is still being written down, nothing is sent: the
   line would leave without it (`dictation.js`). */
let sendHeld = false;

export function holdSend(held) {
  sendHeld = held;
}

/** One submitted line, wherever it came from — with the pictures staged
    beside it, which is what lets a line be nothing but pictures. */
export async function submit(line) {
  // Send is out of reach while a picture is being made (`plates.js`): the
  // box's Enter, and the canvas's, are held the same
  if (sendHeld || isIllustrating()) return;
  const said = line.trim();
  // A line typed during a reply is refused the way every other door
  // refuses it — silence here trains the reader to press Enter twice.
  // An empty line is nothing to send — except on the canvas, where it
  // is the continue the button is captioned with (`facts.layout`, on the
  // app root).
  if ((!said && !staged.length && !continuing()) || midReply()) return;
  if (said && history.at(-1) !== said) history.push(said);
  // Into the store's history too (blanks and immediate repeats are the
  // backend's to skip) — fire-and-forget: the submission itself is the
  // event, and a lost record must not delay or fail it.
  if (said) api.history.create({ text: said }).catch(() => {});
  at = null;
  setValue(composer, "");
  typed = "";
  hideMenu();
  // The tiles go the moment the line does, as the text does: a refusal
  // comes back as a sentence, and the reader starts over.
  const files = await Promise.all(takeStaged().map(encodeFile));
  // Everything typed here is STORY: the framing words ride inside the
  // line and `context.syntax` reads them at the far end. A line opening
  // with an unknown slash word is prose that starts with a slash. On
  // the canvas a line plays AS TYPED, the breaks at its edges its
  // paragraphs — from the text before it and to the model's continuation
  // (`backend.story.play.submit_line` records them so); a command never does.
  const verbatim = continuing() && said && !said.startsWith("/");
  playLine(verbatim ? line : said, files);
}

// Whether the open story is read on the canvas, off the app root
// (`shell.showFacts`): an empty line then continues the story.
const continuing = () => $(".otk-app")?.dataset.layout === "canvas";

// What the box held at the last input event: a refusal above the box
// stands until the WORDS change — iOS Safari fires input events for
// more than typing, and an event that changed nothing must not take a
// refusal down before it was read.
let typed = "";

export function wire() {
  composer.addEventListener("input", () => {
    // A line about the last attempt is over the moment the next one is
    // being typed. The model's question stays until the line is SENT:
    // whatever is typed answers it, and it is read while being answered.
    tell("");
    if (composer.value !== typed) settle();
    typed = composer.value;
    place = box;
    updateMenu();
    paintPickers(); // words typed or gone: the picture button draws them or the scene
  });
  composer.addEventListener("blur", hideMenu);
  // The picture button with words in the box draws them: the line sent as
  // Send sends it, a /draw line — as it is where it is one already.
  drawTypedWith(
    () => composer.value.trim(),
    () => {
      const said = composer.value.trim();
      submit(/^\/draw(\s|$)/.test(said) ? said : `/draw ${said}`);
      paintPickers();
      focusComposer();
    },
  );
  composer.addEventListener("keydown", onKey);
  /* The canvas is typed in at the story's own end (`transcript.showTail`):
     the same menu, at its caret. Its keys reach the menu first, as the
     box's do — while it is up, Enter takes a row and Esc closes it. */
  const flow = $(".otk-transcript");
  flow.addEventListener("input", (event) => {
    if (!event.target.closest?.(".otk-tail")) return;
    settle(); // the words changed: a refusal of the last ones is over
    place = tailHost() ?? box;
    updateMenu();
  });
  flow.addEventListener(
    "keydown",
    (event) => {
      if (place !== box && event.target.closest?.(".otk-tail") && menuKey(event)) {
        event.stopPropagation();
      }
    },
    true,
  );
  flow.addEventListener("focusout", (event) => {
    if (event.target.closest?.(".otk-tail")) hideMenu();
  });
  flow.addEventListener("scroll", () => {
    if (place !== box && !menu.hidden) placeMenu();
  });
  // A picture on the clipboard, pasted while the box has the focus (a
  // paste lands where the focus is, so no other paste is touched), is
  // staged as if picked; only the image items are taken, and a paste
  // that holds none stays the browser's own text paste.
  composer.addEventListener("paste", (event) => {
    const pictures = [...(event.clipboardData?.items ?? [])]
      .filter((item) => item.kind === "file" && item.type.startsWith("image/"))
      .map((item) => item.getAsFile())
      .filter(Boolean);
    if (!pictures.length) return;
    event.preventDefault();
    stage(pictures);
  });
  // Sent by the button, the caret comes back to the box: the next line
  // is typed, not clicked for.
  $(".otk-composer [data-send]")?.addEventListener("click", () => {
    submit(tailText() ?? composer.value); // the canvas's own end, or the box
    focusComposer();
  });
  // The same place, the other half of the turn: what the model is doing
  // is stopped where it was asked for — and the caret comes back to the
  // box, as after Send: what follows a stop is typed.
  $(".otk-composer [data-stop]")?.addEventListener("click", () => {
    stopPlaying();
    focusComposer();
  });
  // The hint that opens the menu by pointer — for the reader who has not
  // found the slash yet.
  $(".otk-composer [data-prefixes]")?.addEventListener("click", () => {
    if (menu.hidden) {
      composer.focus();
      place = box;
      updateMenu({ everything: true });
    } else {
      hideMenu();
    }
  });
  // The machine's own picker, several at once; the caret comes back to
  // the box, where the words to go with them are typed. Two doors to it,
  // the hint and the touch screen's verb, one listener each.
  for (const button of $$(".otk-composer [data-attach]")) {
    button.addEventListener("click", async () => {
      stage(await pickFiles(_PICTURES));
      focusComposer();
    });
  }
}

// ---------- the pictures staged beside the box ----------

function stage(files) {
  for (const file of files) staged.push({ file, url: URL.createObjectURL(file) });
  paintStaged();
}

function takeStaged() {
  /* The files, and the tiles gone: their previews are revoked, the row
     folds away. */
  const taken = staged.splice(0);
  for (const { url } of taken) URL.revokeObjectURL(url);
  paintStaged();
  return taken.map(({ file }) => file);
}

function paintStaged() {
  attach.hidden = staged.length === 0;
  const plural = staged.length === 1 ? "" : "s";
  const rows = [span("otk-attach__label", `${staged.length} picture${plural}`)];
  staged.forEach((picture, i) => {
    /* A tile is paper ground until the preview lands in it — and stays
       so for a picture the browser cannot draw (a HEIC anywhere but
       Safari): the count says it is there, the cross takes it away. */
    const tile = span("otk-thumb otk-thumb--sm");
    const image = element("img");
    image.alt = "";
    image.src = picture.url;
    image.onerror = () => image.remove();
    const drop = element("button", "otk-thumb__drop", "×");
    drop.type = "button";
    drop.setAttribute("aria-label", "Remove this picture");
    drop.onclick = () => {
      URL.revokeObjectURL(picture.url);
      staged.splice(i, 1);
      paintStaged();
      focusComposer();
    };
    tile.append(image, drop);
    rows.push(tile);
  });
  attach.replaceChildren(...rows);
}

function onKey(event) {
  place = box;
  if (menuKey(event)) return;
  if (event.key === "Escape") {
    // Clear is the whole line: the words, and the pictures staged with them.
    setValue(composer, "");
    takeStaged();
    at = null;
    return;
  }
  /* The verbs of the last exchange, on the terminal's keys — ctrl+r and
     ctrl+u as the hints advertise, ctrl+y named in the help window alone —
     answered only HERE, while the box has focus: anywhere else ctrl+r
     belongs to whatever owns it (and ⌘R stays the browser's reload). */
  const verb = { r: "/regen", u: "/undo", y: "/revert" }[event.key];
  if (verb && event.ctrlKey && !event.metaKey) {
    event.preventDefault();
    // a verb out of reach — the last exchange's while a picture of its
    // reply is being made (`plates.js`) — is not run by its key either
    const button = $({ "/regen": "[data-turn='regen']", "/undo": "[data-turn='undo']", "/revert": "[data-revert]" }[verb]);
    if (!button?.inert) run(verb);
    return;
  }
  if ((event.key === "ArrowUp" || event.key === "ArrowDown") && _walkable()) {
    event.preventDefault();
    _walk(event.key === "ArrowUp" ? -1 : 1);
    return;
  }
  if (event.key === "Enter" && !event.shiftKey) {
    /* On a touch screen Enter is the keyboard's only way to a new line,
       so there it writes one and Send sends; a keyboard attached to the
       device still sends with ctrl or ⌘. */
    if (_TOUCH.matches && !event.ctrlKey && !event.metaKey) return;
    event.preventDefault();
    submit(composer.value);
  }
}

function menuKey(event) {
  /* While the menu is up it owns Enter, the arrows and the page keys —
     where the line is typed, the box or the canvas's own end. True when
     it took the key. */
  if (!menu.hidden && offered.length) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      picked = (picked + (event.key === "ArrowDown" ? 1 : offered.length - 1)) % offered.length;
      paintMenu();
      return true;
    }
    if (event.key === "PageDown" || event.key === "PageUp") {
      // A page is what the box shows; the jump clamps at the ends
      // rather than wrapping, as page keys do everywhere.
      event.preventDefault();
      const row = $(".otk-prefix", menu);
      const step = row ? Math.max(1, Math.floor(menu.clientHeight / row.offsetHeight) - 1) : 1;
      picked =
        event.key === "PageDown"
          ? Math.min(offered.length - 1, picked + step)
          : Math.max(0, picked - step);
      paintMenu();
      return true;
    }
    /* Enter takes the highlighted row unless the line already IS that
       row — a fully typed `/me` sends rather than re-completing. An
       inline word never claims Enter: the reader is mid-sentence, and
       Enter there is how the sentence is sent. */
    const typed = place.text().trim();
    const settled = offered[picked]?.token === typed;
    if (event.key === "Tab" || (event.key === "Enter" && !settled && typed.startsWith("/"))) {
      event.preventDefault();
      accept(offered[picked]);
      return true;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      hideMenu();
      return true;
    }
  }
  return false;
}

// ---------- what was sent before ----------

function _walkable() {
  /* Only with nothing to lose: an empty box, or a line this walk put
     there. Anything the reader typed keeps the arrows for its caret. */
  if (!history.length) return false;
  return !composer.value.trim() || (at !== null && composer.value === history[at]);
}

function _walk(step) {
  // Down from a box nobody is walking has nothing to go forward TO.
  if (at === null && step > 0) return;
  const next = at === null ? history.length - 1 : at + step;
  if (next < 0) {
    at = 0;
  } else if (next >= history.length) {
    // Past the newest is the empty box the reader started from.
    at = null;
    setValue(composer, "");
    return;
  } else {
    at = next;
  }
  setValue(composer, history[at]);
  composer.setSelectionRange(composer.value.length, composer.value.length);
}

// ---------- the prefix menu ----------

/* The menu offers what the caret can take: a DIRECTION while the line is
   nothing but its slash word, and the INLINE words while the slash is
   inside a sentence. The rows come from the language either way, so it
   appears here by existing; `… ` is how its rows mark the inline half,
   and a reader types the bare word after it. */

const _INLINE = "… ";

function _prefixes() {
  return syntaxRows().map((row) => ({
    token: row.token.replace(_INLINE, ""),
    inline: row.token.startsWith(_INLINE),
    args: row.args,
  }));
}

/* Cast names where a direction expects one — the RULE is the
   terminal's (`terminal.prompt.completion._cast_rows`, its home, held
   there because the two menus must offer one gesture): names come from
   `api.stories.characters.list`, filter on the raw argument so spaced names match
   whole, none are offered past a `:`, and `/me` inserts `Name: ` where
   the others insert the bare name (the hint is a colon away). */

let _cast = null; // fetched when a name slot first asks; dropped with the menu
let _castAsked = 0;

function nameSlot() {
  /* The opener taking a NAME and the partial before the caret — null
     when the caret is anywhere else. One-line lines only, like the
     opener menu itself. */
  if (!place.oneLine()) return null;
  const m = place.before().match(/^\s*(\/[a-z]+)\s+([^:]*)$/);
  if (!m) return null;
  const spec = _prefixes().find((row) => !row.inline && row.token === m[1]);
  if (!spec || !spec.args.startsWith("NAME")) return null;
  return { token: m[1], partial: m[2] };
}

async function offerNames({ token, partial }) {
  /* Per keystroke, answered out of order like the browser's filter:
     only the newest paints. The cast is read once per menu visit —
     `hideMenu` drops it, so a `/merge` a moment ago is not stale. */
  const mine = ++_castAsked;
  if (_cast === null) {
    try {
      const story = held.story();
      _cast = story === null ? [] : await api.stories.characters.list(story);
    } catch {
      _cast = [];
    }
  }
  if (mine !== _castAsked) return;
  const needle = partial.toLowerCase();
  const insert = (name) => (token === "/me" ? `${name}: ` : `${name} `);
  const was = offered.map((spec) => spec.token).join(" ");
  const matched = _cast.filter((row) => row.name.toLowerCase().startsWith(needle));
  // Every match, in the menu's own scroll — the header carrying the
  // count once the cast runs past what fits at a glance.
  const caption = matched.length > 7 ? `Cast (${matched.length} total)` : "Cast";
  offered = matched.map((row) => ({
    isName: true,
    token: row.name,
    caption,
    insert: insert(row.name),
  }));
  if (offered.map((spec) => spec.token).join(" ") !== was) picked = 0;
  picked = Math.min(picked, Math.max(0, offered.length - 1));
  menu.hidden = offered.length === 0;
  paintMenu();
}

function typing() {
  /* The slash word the caret is in, and whether it opens the line. "" if
     the caret is not in one — the menu has nothing to offer then. */
  const before = place.before();
  const word = before.split(/\s/).pop() ?? "";
  if (!word.startsWith("/")) return { word: "", opens: false };
  return { word, opens: before.trimStart() === word && place.oneLine() };
}

function updateMenu({ everything = false } = {}) {
  /* `everything` is the hint button: with the caret outside a slash
     word, position decides which half applies — a line being opened
     takes the directions, a sentence underway the inline words. */
  const names = everything ? null : nameSlot();
  if (names) {
    if (!offered[0]?.isName) {
      /* The openers must not keep standing — and answering Enter —
         while the cast is fetched: a beat with no menu over a stale
         accept. The names paint the moment the read returns. */
      offered = [];
      menu.hidden = true;
    }
    offerNames(names);
    return;
  }
  _castAsked++; // a paint in flight must not land over the openers
  const { word, opens } = typing();
  const was = offered.map((spec) => spec.token).join(" ");
  if (everything) {
    const opening = !place.before().trim();
    offered = _prefixes().filter((spec) => spec.inline !== opening);
  } else {
    offered = !word
      ? []
      : _prefixes().filter((spec) => spec.inline !== opens && spec.token.startsWith(word));
  }
  // A different set of rows is a different question: keeping the old
  // position would preselect a prefix nobody navigated to, and Enter
  // would take it.
  if (offered.map((spec) => spec.token).join(" ") !== was) picked = 0;
  picked = Math.min(picked, Math.max(0, offered.length - 1));
  menu.hidden = offered.length === 0;
  paintMenu();
}

function paintMenu() {
  // The cast wears its own box: narrower, capped, scrolling.
  menu.classList.toggle("otk-prefixes--cast", Boolean(offered[0]?.isName));
  const rows = [];
  let heading = null;
  offered.forEach((spec, i) => {
    // Every token has a row in `_MENU` — held by the architecture test,
    // so a new framing word fails the suite instead of a blank caption.
    // A cast name is not a token: its caption is the cast's own, and
    // the row is the name alone — full width, never wrapped.
    const [group, means] = spec.isName
      ? [spec.caption, ""]
      : (_MENU[_bare(spec.token)] ?? [null, ""]);
    // A caption between the rows, wherever the half of the language changes.
    // It is not a row: the cursor walks `.otk-prefix` alone.
    if (group && group !== heading) {
      heading = group;
      const caption = element("span", "otk-prefixes__group");
      caption.append(span("otk-label", group));
      rows.push(caption);
    }
    const option = element("button", spec.isName ? "otk-prefix otk-prefix--name" : "otk-prefix");
    option.type = "button";
    option.setAttribute("role", "option");
    option.setAttribute("aria-selected", String(i === picked));
    option.append(span("otk-prefix__token", _bare(spec.token)));
    if (!spec.isName) option.append(span("otk-prefix__desc", means));
    if (i === picked) queueMicrotask(() => option.scrollIntoView({ block: "nearest" }));
    option.onmousedown = (event) => {
      event.preventDefault();
      accept(spec);
    };
    rows.push(option);
  });
  menu.replaceChildren(...rows);
  placeMenu();
}

function placeMenu() {
  /* Over the box, where the stylesheet puts it; at the caret where the
     line is typed in the story's own text — below it while there is room,
     above it otherwise. */
  const caret = menu.hidden ? null : place.anchor();
  if (!caret) {
    menu.removeAttribute("style");
    return;
  }
  const gap = 6;
  Object.assign(menu.style, { position: "fixed", bottom: "auto", marginBottom: "0" });
  const left = Math.min(caret.left, innerWidth - menu.offsetWidth - 8);
  const below = caret.bottom + gap;
  const room = below + menu.offsetHeight <= innerHeight - 8;
  menu.style.left = `${Math.max(8, left)}px`;
  menu.style.top = `${room ? below : Math.max(8, caret.top - gap - menu.offsetHeight)}px`;
}

function accept(spec) {
  if (spec.isName) {
    // The name replaces the argument typed so far; what follows it is
    // the rule's (`Name: ` after /me, the bare name elsewhere).
    place.replace(nameSlot()?.partial.length ?? 0, spec.insert);
    hideMenu();
    return;
  }
  /* A prefix is chosen to be written after, so the space comes with it.
     It replaces the slash word the caret is in — or lands at the caret
     when the menu was opened by the hint — and leaves the prompt around
     it alone. */
  const taken = `${spec.token} `;
  const word = place.before().split(/\s/).pop() ?? "";
  place.replace(word.startsWith("/") ? word.length : 0, taken);
  hideMenu();
  // A framing word that takes a name continues straight into the cast:
  // the menu follows the caret rather than waiting for a keystroke.
  updateMenu();
}

function hideMenu() {
  menu.hidden = true;
  menu.removeAttribute("style");
  offered = [];
  _cast = null;
}
