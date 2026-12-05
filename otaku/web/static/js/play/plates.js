/* The illustrator's pictures in the story: a plate after the turn they
   show — a reply, or a `/draw` line — as a book sets one — a pile of the message's pictures, one shown
   at a time, the rest lying behind it as sheet edges, two at most. The
   tabs inside the picture and the edges step through the pile, the count
   in the caption; the one stepped to is what the message shows from then
   on, a reload too. On hover the picture's corner holds the pencil, which
   turns it over to the prompt it was drawn from — redraw from there sends
   the prompt as edited — and the library's cross, which deletes it. A
   redraw never replaces: the new picture is added to the pile and shown
   while it is made — "prompting" while the model writes what to draw,
   then "drawing" with the engine's step of how many once it says, one
   timer across both, the picture so far as the engine sends it — and
   stop drops it, the picture it came from shown again. One that could not
   be made stays on top, the backend's sentence saying why in its well,
   until the page draws the plate again.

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
import { tell } from "../kit/status.js";
import * as held from "./held.js";

const transcript = $(".otk-transcript");
// What the well says while a picture loads, and while one is made: the
// model writing what to draw, then the engine drawing it.
const _LABEL = "scene illustration";
const _PROMPTING = "prompting · ";
const _DRAWING = "drawing · ";
// The caption of the picture being made, before it has one of its own.
const _MAKING = "Drawing the scene…";
// How often the illustrator at work is asked how far it is.
const _FOLLOW_MS = 1000;
// The most sheet edges a pile shows behind the picture.
const _EDGES = 2;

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
  const asked = await api.stories.illustrator.create(story, { message_id: Number(newest.dataset.message) });
  tell(asked.notice, asked.refused ? "otk-error" : "");
  if (!asked.refused) follow(story);
}

async function redraw(plate, prompt = null) {
  const story = held.story();
  const shown = findShown(plate);
  if (story === null || !shown) return;
  const fields = prompt === null ? {} : { prompt };
  const asked = await api.stories.illustrations.redraws.create(story, shown.id, fields);
  tell(asked.notice, asked.refused ? "otk-error" : "");
  if (asked.refused) return;
  delete plate.dataset.prompting;
  follow(story);
}

async function stopMaking() {
  const story = held.story();
  if (story === null) return;
  const stopped = await api.stories.illustrator.delete(story);
  tell(stopped.notice, stopped.refused ? "otk-error" : "");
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
  const edge = element("button", "otk-plate__edge");
  edge.type = "button";
  edge.dataset.plateVerb = "turn";
  edge.setAttribute("aria-label", "Turn to the next illustration");
  pile.append(pic, back, edge);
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
     made, how many lie behind, the count and the steps. */
  const pile = piles.get(plate);
  const size = sizeOf(pile);
  const shown = pile.versions[pile.at] ?? null;
  const isMakingShown = pile.isMaking && pile.at === pile.versions.length;
  plate.dataset.many = String(size > 1);
  plate.dataset.behind = String(Math.min(Math.max(size - 1, 0), _EDGES));
  if (isMakingShown) plate.dataset.drawing = "true";
  else delete plate.dataset.drawing;
  // one that could not be made: why, in its well
  if (isMakingShown && pile.failure) plate.dataset.failed = "true";
  else delete plate.dataset.failed;
  $(".otk-plate__failure", plate).textContent = pile.failure;
  const caption = isMakingShown ? (pile.failure ? "" : _MAKING) : (shown?.caption ?? "");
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
  else if (named === "stop") stopMaking();
  else if (named === "edit") openPrompt(plate);
  else if (named === "cancel") delete plate.dataset.prompting;
  else if (named === "delete") deleteShown(plate);
  else if (named === "turn") step(plate, (pile.at + 1) % sizeOf(pile));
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

async function redrawPlate(story, messageId, { isMaking = false, failure = "" } = {}) {
  /* The plate of `messageId` drawn again from its message as the store
     holds it — a picture being made added on top where `isMaking`, or one
     that could not be, `failure` saying why — gone where nothing is left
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
  piles.set(plate, { versions, at, isMaking, failure });
  render(plate);
  if (old) reflow(() => old.replaceWith(plate), { shrinking: true });
  else reflow(() => article.append(plate));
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
      await redrawPlate(now.story, work.message_id, { isMaking: true });
    }
    showMaking(now, work);
    now.timer = setTimeout(() => ask(now), _FOLLOW_MS);
    return;
  }
  if (now.quiet) isElsewhere = true;
  end(now);
  // a picture that could not be made stays, saying why; one stopped goes
  const isFailed = work.status === "failed";
  const failure = isFailed ? (work.report ?? "") : "";
  await redrawPlate(now.story, work.message_id, { isMaking: isFailed, failure });
  if (!now.quiet && work.report) tell(work.report, isFailed ? "otk-error" : "");
}

function showMaking(now, work) {
  // the well of the picture being made: what is being done — drawing, its
  // step of how many once the engine says ("3 of 8") — the time since the
  // page began to show it, one timer across both, and the picture so far
  // once the engine sends one
  const plate = $(`.otk-plate[data-plate="${work.message_id}"]`, transcript);
  if (!plate) return;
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
