/* The illustrator's pictures in the story: a plate after the turn they
   show — a reply, or a `/draw` line — as a book sets one — a pile of the
   message's pictures, one shown at a time, the rest lying behind it as
   sheets on either side, those before it on the left and those after on
   the right, three a side at most. The tabs inside the picture step
   through the pile, the count in the caption; the one stepped to is what the message shows from then
   on, a reload too. On hover the picture's corner holds the pencil, which
   turns it over to the prompt it was drawn from — redraw from there sends
   the prompt as edited — and the library's cross, which deletes it. A
   redraw never replaces: the new picture is added to the pile and shown
   while it is made — "prompting" while the model writes what to draw,
   then "drawing" with the engine's step of how many once it says, one
   timer across both, the picture so far as the engine sends it. Stopped
   ("stopping…" from the click), it stays on top, still, its well saying
   "cancelled" and its verb "stopped"; one that could not be made stays
   too, the backend's sentence saying why in its well — each until the
   page draws the plate again.

   The transcript draws a plate with its reply (`makeReplyPlate`) and says
   how the flow changes with a reader's place kept (`whenPlatesChange`);
   this file follows the illustrator — from the composer's picture button,
   a plate's redraw, and the heartbeat, which finds one started elsewhere
   (`noteIllustrator`) — and draws a plate again from its message once its
   work is over. The plate's sentences are the backend's; its words — the
   verbs, the well's labels — are the page's. */

import { api } from "../api/index.js";
import { askConfirm } from "../kit/browser.js";
import { $, $$, LINE_STROKE, element, span, svgElement } from "../kit/dom.js";
import { openPicture } from "../kit/pictures.js";
import { complain, settle, tell } from "../kit/status.js";
import * as held from "./held.js";

const transcript = $(".otk-transcript");
// What the well says while a picture loads, and while one is made: the
// model writing what to draw, then the engine drawing it.
const _LABEL = "scene illustration";
const _PROMPTING = "prompting · ";
const _DRAWING = "drawing · ";
// what a stopped one's well says in their place
const _CANCELLED = "cancelled";
// The stop verb once clicked, until the illustrator has stopped, and after.
const _STOPPING = "stopping…";
const _STOPPED = "stopped";
// The caption of the picture being made, before it has one of its own.
const _MAKING = "Drawing the scene…";
// How often the illustrator at work is asked how far it is.
const _FOLLOW_MS = 1000;
// What a reply played this visit holds after its words, which a reload
// does not draw: a plate goes ahead of it.
const _PLAYED_ONLY = ":scope > .otk-error, :scope > .otk-verbose, :scope > .otk-generating__status";
// The most sheets a pile shows on either side of the picture: those
// before it on the left, those after on the right.
const _SHEETS = 3;

// Each plate's pile: the message's pictures, the one shown, whether a new
// one is being made — the last of the pile while it is — and why it could
// not be, once it failed (`failure`, "" while it is being made).
const piles = new WeakMap();

// How the flow changes with the reader's place kept — the transcript's,
// once it says (`whenPlatesChange`): `shrinking` where the change gives
// up room.
let reflow = (change) => change();

// The illustrator followed: the story, the message it pictures, when the
// page began to show it, the step its preview was last read at, and the
// next ask. None while nothing is followed.
let following = null;
// The heartbeat said the illustrator runs, and the story held had nothing
// at work: not followed again until the heartbeat says it stopped.
let isElsewhere = false;

/** How the transcript changes the flow with the reader's place kept. */
export function whenPlatesChange(change) {
  reflow = change;
}

/** The plate a turn is drawn with — a reply, or a /draw line: its
    message's pictures, the one it shows on top; null for a message never
    pictured. */
export function makeReplyPlate(turn) {
  const versions = turn.illustrations ?? [];
  if (!versions.length) return null;
  const plate = makePlate(turn.id);
  const shown = versions.findIndex((each) => each.selected);
  piles.set(plate, { versions, at: shown < 0 ? versions.length - 1 : shown, isMaking: false, failure: "" });
  render(plate);
  return plate;
}

/** The composer's picture button and the plates' verbs, listened to. */
export function wire() {
  for (const button of $$("[data-illustrate]")) button.addEventListener("click", illustrate);
  transcript.addEventListener("click", onPlate);
  transcript.addEventListener("keydown", onPlateKey);
}

/** What the heartbeat says of the illustrator: at work, the story held is
    followed — a picture asked in another tab, or before a reload. */
export function noteIllustrator(agent) {
  const running = agent?.state === "running";
  if (!running) isElsewhere = false;
  const story = held.story();
  if (running && !following && !isElsewhere && story !== null) follow(story, { quiet: true });
}

// ---------- asking ----------

async function illustrate() {
  // the scene as it stands: the newest reply drawn
  const story = held.story();
  const newest = $$(".otk-reply[data-message]", transcript).at(-1);
  if (story === null || !newest) return;
  settle(); // asked again: what refused the last ask is over
  const asked = await api.stories.illustrator.create(story, { message_id: Number(newest.dataset.message) });
  // asked by the reader, so a refusal stands where they look, above the box
  if (asked.refused) {
    complain(asked.notice);
    return;
  }
  tell(asked.notice);
  follow(story);
}

async function redraw(plate, prompt = null) {
  /* The new picture's well on top at once — the picture it is drawn from
     never shown again meanwhile — while the redraw is asked; refused, the
     plate is drawn again from its message as it stands. */
  const story = held.story();
  const shown = findShown(plate);
  if (story === null || !shown) return;
  const pile = piles.get(plate);
  Object.assign(pile, {
    isMaking: true,
    at: pile.versions.length,
    failure: "",
    isCancelled: false,
    caption: shown.caption,
  });
  delete plate.dataset.prompting;
  render(plate);
  // a redraw asks no model: it is drawing from the first
  $(".otk-plate__phase", plate).textContent = _DRAWING;
  const fields = prompt === null ? {} : { prompt };
  const asked = await api.stories.illustrations.redraws.create(story, shown.id, fields);
  tell(asked.notice, asked.refused ? "otk-error" : "");
  if (asked.refused) {
    await redrawPlate(story, Number(plate.dataset.plate));
    return;
  }
  follow(story);
}

async function stopMaking(plate) {
  // the verb says so at once, and takes no second click; the run's end
  // draws the plate again, the verb reading "stopped"
  const story = held.story();
  if (story === null) return;
  const verb = $(".otk-plate__verb--stop", plate);
  verb.textContent = _STOPPING;
  verb.disabled = true;
  const stopped = await api.stories.illustrator.delete(story);
  tell(stopped.notice, stopped.refused ? "otk-error" : "");
  if (stopped.refused && verb.isConnected) {
    verb.textContent = "stop";
    verb.disabled = false;
  }
}

async function deleteShown(plate) {
  // the library's cross, asked as the library asks it
  const story = held.story();
  const shown = findShown(plate);
  if (story === null || !shown) return;
  const choice = await askConfirm({
    title: "Delete this illustration?",
    body: "It goes from the message's pictures; the one before it is shown.",
    action: "Delete",
  });
  if (choice !== "confirm") return;
  const gone = await api.stories.illustrations.delete(story, shown.id);
  tell(gone.notice, gone.refused ? "otk-error" : "");
  if (!gone.refused) await redrawPlate(story, Number(plate.dataset.plate));
}

function step(plate, to) {
  /* The pile turned to `to`: shown at once, and, a stored picture, what
     its message shows from now on — the picture being made is only
     looked at. */
  const pile = piles.get(plate);
  if (!pile || to < 0 || to >= sizeOf(pile)) return;
  pile.at = to;
  render(plate);
  const version = pile.versions[to];
  const story = held.story();
  if (!version || version.selected || story === null) return;
  for (const each of pile.versions) each.selected = each === version;
  api.stories.illustrations.update(story, version.id, { selected: true }).then((picked) => {
    if (picked.refused) tell(picked.notice, "otk-error");
  });
}

// ---------- the plate ----------

function makePlate(messageId) {
  /* The design's plate, empty: the frame — the pencil and the cross in
     its corner, the steps, the pile with the picture, its back and its
     edges — and the caption with the count and the verbs. `render`
     fills it from its pile. */
  const plate = element("figure", "otk-plate");
  plate.dataset.plate = messageId;
  plate.tabIndex = -1;
  const frame = element("div", "otk-plate__frame");
  const edit = corner("otk-plate__corner--edit", "edit", "Edit the prompt", pencil());
  const remove = corner("", "delete", "Delete this illustration", "✕");
  const pile = element("div", "otk-plate__pile");
  const pic = element("div", "otk-plate__pic");
  pic.setAttribute("role", "button");
  pic.tabIndex = 0;
  pic.setAttribute("aria-label", "See it full size");
  const image = element("img", "otk-plate__image");
  image.alt = "";
  const preview = element("img", "otk-plate__preview");
  preview.alt = "";
  preview.hidden = true;
  const label = span("otk-plate__label");
  label.append(span("otk-plate__phase"), span("otk-plate__steps"), span("otk-plate__time", "0:00"));
  const making = span("otk-plate__drawing");
  making.append(preview, label, span("otk-plate__failure"), span("otk-plate__creep"));
  pic.append(image, span("otk-plate__label otk-plate__loading", _LABEL), making);
  const back = element("div", "otk-plate__back");
  const prompt = element("textarea", "otk-plate__prompt");
  prompt.setAttribute("aria-label", "Prompt");
  const foot = element("div", "otk-plate__backfoot");
  foot.append(
    span("otk-plate__hint", "redraw adds a new picture; this one stays"),
    verb("cancel", "cancel"),
    verb("redraw-from", "redraw", "otk-plate__verb--go"),
  );
  back.append(span("otk-label", "The prompt"), prompt, foot);
  // the sheets behind it, the deeper the further out and the shorter
  const sheets = [];
  for (const side of ["before", "after"]) {
    for (let depth = 1; depth <= _SHEETS; depth += 1) {
      const sheet = span("otk-plate__sheet");
      sheet.dataset.side = side;
      sheet.dataset.depth = String(depth);
      sheet.setAttribute("aria-hidden", "true");
      sheets.push(sheet);
    }
  }
  pile.append(...sheets, pic, back);
  frame.append(edit, remove, stepButton("prev"), pile, stepButton("next"));
  const cap = element("figcaption", "otk-plate__cap");
  const count = span("otk-plate__count");
  count.append(span("otk-plate__n"), " of ", span("otk-plate__of"));
  cap.append(
    span("otk-plate__title"),
    count,
    verb("redraw", "redraw"),
    verb("stop", "stop", "otk-plate__verb--stop"),
  );
  plate.append(frame, cap);
  return plate;
}

function render(plate) {
  /* The plate as its pile stands: the picture shown or the one being
     made, the sheets of those before it and after it on either side,
     the count and the steps. */
  const pile = piles.get(plate);
  const size = sizeOf(pile);
  const shown = pile.versions[pile.at] ?? null;
  const isMakingShown = pile.isMaking && pile.at === pile.versions.length;
  plate.dataset.many = String(size > 1);
  const lying = { before: pile.at, after: size - 1 - pile.at };
  for (const sheet of $$(".otk-plate__sheet", plate)) {
    sheet.hidden = Number(sheet.dataset.depth) > Math.min(lying[sheet.dataset.side], _SHEETS);
  }
  if (isMakingShown) plate.dataset.drawing = "true";
  else delete plate.dataset.drawing;
  // one that could not be made: why, in its well
  if (isMakingShown && pile.failure) plate.dataset.failed = "true";
  else delete plate.dataset.failed;
  $(".otk-plate__failure", plate).textContent = pile.failure;
  // one stopped: its well stays, still, the label saying so
  const isCancelledShown = isMakingShown && pile.isCancelled;
  if (isCancelledShown) {
    plate.dataset.cancelled = "true";
    $(".otk-plate__phase", plate).textContent = _CANCELLED;
    $(".otk-plate__steps", plate).textContent = "";
    $(".otk-plate__time", plate).textContent = "";
    // the caption stays as it read while it was made, its verb saying so
    const verb = $(".otk-plate__verb--stop", plate);
    verb.textContent = _STOPPED;
    verb.disabled = true;
  } else {
    delete plate.dataset.cancelled;
  }
  // one being made goes by what it shows as soon as that is written
  const making = pile.caption || _MAKING;
  const caption = isMakingShown ? (pile.failure ? "" : making) : (shown?.caption ?? "");
  plate.setAttribute("aria-label", caption || _LABEL);
  $(".otk-plate__title", plate).textContent = caption;
  const image = $(".otk-plate__image", plate);
  if (shown) {
    image.src = api.pictures.url(shown.picture.file);
    image.alt = shown.caption;
  } else {
    image.removeAttribute("src");
  }
  image.hidden = !shown;
  $(".otk-plate__loading", plate).hidden = Boolean(shown);
  $(".otk-plate__n", plate).textContent = String(pile.at + 1);
  $(".otk-plate__of", plate).textContent = String(size);
  $("[data-plate-step='-1']", plate).disabled = pile.at <= 0;
  $("[data-plate-step='1']", plate).disabled = pile.at >= size - 1;
}

function corner(modifier, name, label, glyph) {
  // the library's corner button: a cross, or the pencil in its box
  const button = element("button", `otk-pics__remove otk-plate__corner ${modifier}`.trim());
  button.type = "button";
  button.dataset.plateVerb = name;
  button.setAttribute("aria-label", label);
  button.title = label;
  button.append(glyph);
  return button;
}

function pencil() {
  const glyph = svgElement("svg", { viewBox: "0 0 24 24", width: "12", height: "12", "aria-hidden": "true" });
  glyph.append(svgElement("path", { d: "M12 20h9", ...LINE_STROKE }));
  glyph.append(svgElement("path", { d: "M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z", ...LINE_STROKE }));
  return glyph;
}

function stepButton(way) {
  // a see-through tab inside the picture's edge
  const button = element("button", `otk-plate__step otk-plate__step--${way}`);
  button.type = "button";
  button.dataset.plateStep = way === "prev" ? "-1" : "1";
  button.setAttribute("aria-label", way === "prev" ? "Previous illustration" : "Next illustration");
  const glyph = svgElement("svg", { class: "otk-plate__chev", viewBox: "0 0 24 24", "aria-hidden": "true" });
  glyph.append(svgElement("path", { d: way === "prev" ? "m15 6-6 6 6 6" : "m9 6 6 6-6 6" }));
  button.append(glyph);
  return button;
}

function verb(name, word, modifier = "") {
  const button = element("button", `otk-plate__verb ${modifier}`.trim(), word);
  button.type = "button";
  button.dataset.plateVerb = name;
  return button;
}

const sizeOf = (pile) => pile.versions.length + (pile.isMaking ? 1 : 0);

function findShown(plate) {
  // the stored picture on top; null while the one being made is
  const pile = piles.get(plate);
  return pile?.versions[pile.at] ?? null;
}

function onPlate(event) {
  const plate = event.target.closest(".otk-plate");
  if (!plate || !piles.has(plate)) return;
  const pile = piles.get(plate);
  const named = event.target.closest("[data-plate-verb]")?.dataset.plateVerb;
  const stepped = event.target.closest("[data-plate-step]");
  if (named === "redraw") redraw(plate);
  else if (named === "redraw-from") redraw(plate, $(".otk-plate__prompt", plate).value);
  else if (named === "stop") stopMaking(plate);
  else if (named === "edit") openPrompt(plate);
  else if (named === "cancel") delete plate.dataset.prompting;
  else if (named === "delete") deleteShown(plate);
  else if (stepped) step(plate, pile.at + Number(stepped.dataset.plateStep));
  else if (event.target.closest(".otk-plate__pic")) openPile(plate);
}

function onPlateKey(event) {
  // the arrow keys step a plate that holds the focus; Esc turns it back
  const plate = event.target.closest?.(".otk-plate");
  if (!plate || !piles.has(plate)) return;
  if (event.key === "Escape") {
    delete plate.dataset.prompting;
    return;
  }
  if (event.target.closest("textarea")) return;
  const pile = piles.get(plate);
  if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
    event.preventDefault();
    step(plate, pile.at + (event.key === "ArrowLeft" ? -1 : 1));
  } else if (event.key === "Enter" && event.target.matches(".otk-plate__pic")) {
    event.preventDefault();
    openPile(plate);
  }
}

function openPile(plate) {
  // the pile on the desk: its stored pictures, stepped the same way;
  // one being made, or turned over, has nothing to enlarge
  if (plate.dataset.drawing === "true" || plate.dataset.prompting === "true") return;
  const pile = piles.get(plate);
  const versions = pile.versions;
  if (!versions.length) return;
  openPicture(
    versions.map((each) => each.picture),
    Math.min(pile.at, versions.length - 1),
    { titles: versions.map((each) => each.caption), onShow: (at) => step(plate, at) },
  );
}

function openPrompt(plate) {
  // the picture turned over to the prompt it was drawn from
  const shown = findShown(plate);
  if (!shown) return;
  const prompt = $(".otk-plate__prompt", plate);
  prompt.value = shown.prompt;
  plate.dataset.prompting = "true";
  prompt.focus();
}

async function redrawPlate(
  story,
  messageId,
  { isMaking = false, failure = "", isCancelled = false, caption = "" } = {},
) {
  /* The plate of `messageId` drawn again from its message as the store
     holds it — a picture being made added on top where `isMaking`, its
     `caption` once written, or one that could not be, `failure` saying
     why, or one stopped, where `isCancelled` — gone where nothing is left
     to show, and nothing done where the story held is no longer
     `story`. */
  const message = await api.stories.messages.get(story, messageId);
  if (message.refused || held.story() !== story || isOneText()) return;
  // the turn the picture is of: a reply, or a /draw line
  const article = $(`[data-message="${messageId}"]`, transcript);
  if (!article) return;
  const old = $(`.otk-plate[data-plate="${messageId}"]`, transcript);
  const versions = message.illustrations ?? [];
  if (!versions.length && !isMaking) {
    if (old) reflow(() => old.remove(), { shrinking: true });
    return;
  }
  const plate = makePlate(messageId);
  const selected = versions.findIndex((each) => each.selected);
  const at = isMaking ? versions.length : selected < 0 ? versions.length - 1 : selected;
  piles.set(plate, { versions, at, isMaking, failure, isCancelled, caption });
  render(plate);
  if (old) reflow(() => old.replaceWith(plate), { shrinking: true });
  /* Right after the turn's words, as a stored turn draws it: ahead of what
     only a reply played this visit holds after them — a failure, the stats
     line, the status row it keeps the room of (`transcript.endTurn`) — so
     the plate stands where a reload sets it. */
  else reflow(() => article.insertBefore(plate, $(_PLAYED_ONLY, article)));
}

const isOneText = () => transcript.dataset.transcript === "canvas";

// ---------- following the illustrator ----------

function follow(story, { quiet = false } = {}) {
  /* The illustrator's work on `story`, asked every second while it runs:
     the picture being made shown on top of its message's pile, the time
     and the picture so far; once over, the plate drawn again from its
     message and how it ended said. `quiet`: started by the heartbeat —
     work found over is not said again. */
  if (following) clearTimeout(following.timer);
  following = { story, messageId: null, started: Date.now(), previewStep: -1, timer: 0, quiet };
  markBusy(true);
  ask(following);
}

async function ask(now) {
  const work = await api.stories.illustrator.get(now.story);
  if (following !== now) return;
  if (work.refused || held.story() !== now.story) {
    end(now);
    return;
  }
  if (work.status === "running") {
    now.quiet = false;
    if (now.messageId !== work.message_id) {
      now.messageId = work.message_id;
      await redrawPlate(now.story, work.message_id, { isMaking: true, caption: work.caption });
    }
    showMaking(now, work);
    now.timer = setTimeout(() => ask(now), _FOLLOW_MS);
    return;
  }
  if (now.quiet) isElsewhere = true;
  end(now);
  // a picture that could not be made stays, saying why; one stopped
  // stays too, saying so
  const isFailed = work.status === "failed";
  const isCancelled = work.status === "cancelled";
  const failure = isFailed ? (work.report ?? "") : "";
  await redrawPlate(now.story, work.message_id, {
    isMaking: isFailed || isCancelled,
    failure,
    isCancelled,
    caption: work.caption,
  });
  if (!now.quiet && work.report) tell(work.report, isFailed ? "otk-error" : "");
}

function showMaking(now, work) {
  // the well of the picture being made: what is being done — drawing, its
  // step of how many once the engine says ("3 of 8") — the time since the
  // page began to show it, one timer across both, and the picture so far
  // once the engine sends one
  const plate = $(`.otk-plate[data-plate="${work.message_id}"]`, transcript);
  if (!plate) return;
  const pile = piles.get(plate);
  if (pile && work.caption && pile.caption !== work.caption) {
    // what it shows, written: the caption in place of "Drawing the scene…"
    pile.caption = work.caption;
    render(plate);
  }
  $(".otk-plate__phase", plate).textContent = work.is_drawing ? _DRAWING : _PROMPTING;
  const isCounted = work.is_drawing && work.total > 0;
  $(".otk-plate__steps", plate).textContent = isCounted ? `${work.step} of ${work.total} · ` : "";
  const seconds = Math.floor((Date.now() - now.started) / 1000);
  const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  $(".otk-plate__time", plate).textContent = clock;
  if (work.can_preview && work.step !== now.previewStep) {
    now.previewStep = work.step;
    const preview = $(".otk-plate__preview", plate);
    // an address of its own at every step: an image the page has shown is
    // kept in its memory by its address, whatever the server says
    preview.src = `${api.stories.illustrator.preview.url(now.story)}?drawn=${now.started}-${work.step}`;
    preview.hidden = false;
  }
}

function end(now) {
  if (following === now) following = null;
  clearTimeout(now.timer);
  markBusy(false);
}

function markBusy(isBusy) {
  for (const button of $$("[data-illustrate]")) button.setAttribute("aria-busy", String(isBusy));
}
