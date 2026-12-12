/* The story's state as it stood at the lowest message on screen — the
   supervisor's (`api.stories.messages.state`): one line under the running
   head — where, when and who — and the whole of it unfolding from that
   line over the transcript, where the author edits it (its `overrides`). The line
   follows the reader's scroll and keeps its height whatever it shows, so
   the transcript under it never moves; what changes its height — the
   story's supervisor switched — is given back to the transcript's scroll. */

import { api } from "../api/index.js";
import { $, $$, element, span } from "../kit/dom.js";
import { findFace } from "../kit/faces.js";
import { capitalized } from "../kit/format.js";
import { tell } from "../kit/status.js";
import * as held from "./held.js";

const wrap = $(".otk-svwrap");
const line = $(".otk-svhead", wrap);
const place = $(".otk-svhead__place", wrap);
const when = $("[data-sv-when]", wrap);
const faces = $(".otk-svfaces", wrap);
const drop = $(".otk-svdrop", wrap);
const scroller = $(".otk-svdrop__scroll", wrap);
const sheet = $(".otk-sv__body", wrap);
const transcript = $(".otk-transcript");

// What holds an empty line's height: a text with nothing in it has none.
const BLANK = " ";

// How long regenerate watches its review, in seconds — one that thinks on a
// slow model takes minutes — before leaving its end to the heartbeat.
const REVIEW_PATIENCE = 600;

let story = null; // the story the answers below are about
let following = { enabled: false, stateStored: false }; // its supervisor setting, and whether a state stands
const answers = new Map(); // a message's id → the state as it stood there, or null
let at; // the message the line was last read at
let shown = null; // the state drawn, and the one before it
let editing = null; // the unit open for editing
let pressed = null; // where the last press began
let scheduled = false;
let reviewing = false; // the supervisor at work, as the heartbeat last said

/** Wire the line and the sheet: the reader's scroll and the transcript's
    changes move the line, a click or a key opens, folds and edits. */
export function wire() {
  if (!wrap) return;
  transcript.addEventListener("scroll", schedule, { passive: true });
  new MutationObserver(schedule).observe(transcript, { childList: true });
  window.addEventListener("resize", schedule);
  let height = wrap.offsetHeight;
  new ResizeObserver(() => {
    const now = wrap.offsetHeight;
    transcript.scrollTop += now - height;
    height = now;
  }).observe(wrap);
  document.addEventListener(
    "pointerdown",
    (event) => {
      pressed = event.target;
    },
    true,
  );
  document.addEventListener("click", onClick);
  document.addEventListener("keydown", onKey, true);
  window.addEventListener("resize", fit);
}

/** What the heartbeat says of the supervisor: the lamp blinks while it is
    at work, and a review over is read again. */
export function noteSupervisor(agent) {
  const running = agent?.state === "running";
  if (running) document.body.dataset.supervisor = "reading";
  else delete document.body.dataset.supervisor;
  if (reviewing && !running) refresh();
  reviewing = running;
}

/** Everything read again — after a review, or the story's settings
    written. */
export function refresh() {
  story = undefined;
  schedule();
}

// ---------- following the reader ----------

function schedule() {
  if (scheduled) return;
  scheduled = true;
  requestAnimationFrame(() => {
    scheduled = false;
    follow();
  });
}

async function follow() {
  if (editing) return;
  const id = held.story();
  if (id !== story) {
    story = id;
    answers.clear();
    at = undefined;
    following = id === null ? { enabled: false, stateStored: false } : await supervisorOf(id);
    if (story !== id) return;
  }
  // the supervisor off, nothing is asked where the story has no state at all
  if (!following.enabled && !following.stateStored) {
    wrap.hidden = true;
    return;
  }
  const message = lowestMessage();
  if (message === at) return;
  at = message;
  const state = message === null ? null : await stateAt(message);
  const previous = state === null ? null : await previousOf(state);
  if (at !== message || editing) return;
  draw(state, previous);
  // no state at the reader's place, no line: the transcript takes its room,
  // held in place by the wrap's resize watch (`wire`)
  wrap.hidden = state === null;
}

/** The story's supervisor setting, and — asked only while it is off,
    once a story — whether a state stands on its chain. */
async function supervisorOf(id) {
  const setting = await api.stories.settings.get(id, "supervisor");
  const enabled = !setting.refused && setting.enabled;
  const stateStored = enabled || !(await api.stories.state.get(id)).refused;
  return { enabled, stateStored };
}

/** The lowest stored message the transcript shows, by its id; null for
    none. */
function lowestMessage() {
  const bottom = transcript.getBoundingClientRect().bottom;
  const drawn = $$("[data-message]", transcript);
  for (let i = drawn.length - 1; i >= 0; i--) {
    if (drawn[i].getBoundingClientRect().top < bottom) return Number(drawn[i].dataset.message);
  }
  return null;
}

/** The state as the story stood at a message, read once; null for none. */
function stateAt(message) {
  if (!answers.has(message)) {
    answers.set(
      message,
      api.stories.messages.state.get(story, message).then((answer) => (answer.refused ? null : answer)),
    );
  }
  return answers.get(message);
}

/** The state before `state` along the chain, what its changes are told
    against; null for none. */
async function previousOf(state) {
  const ids = $$("[data-message]", transcript).map((node) => Number(node.dataset.message));
  const i = ids.indexOf(state.message_id);
  if (i <= 0) return null;
  const before = await stateAt(ids[i - 1]);
  return before && before.message_id !== state.message_id ? before : null;
}

// ---------- drawing ----------

function draw(state, previous) {
  shown = state === null ? null : { state, previous };
  wrap.dataset.svState = state === null ? "none" : "shown";
  if (state === null) {
    place.textContent = BLANK;
    when.textContent = BLANK;
    faces.replaceChildren();
    sheet.replaceChildren();
    if (isOpen()) unfold(false);
    return;
  }
  const record = state.record;
  const setting = record.setting ?? {};
  place.textContent = text(setting.place) || BLANK;
  when.textContent = [dayText(setting.days_passed), capitalized(text(setting.time))].filter(Boolean).join(" · ") || BLANK;
  // the full state first, every section of it whatever the story follows:
  // the scene is where the line's facts are edited
  sheet.replaceChildren(sceneSection(state, previous), worldSection(state, previous), castSection(state, previous));
  const before = new Set(onStage(previous?.record).map((name) => name.toLowerCase()));
  faces.replaceChildren(
    ...onStage(record).map((name) => {
      const portrait = state.portraits?.[name] ?? null;
      const face = element("button", portrait ? "otk-svface" : "otk-svface otk-svface--none");
      face.dataset.svChar = name;
      face.dataset.svDropTo = name;
      if (previous && !before.has(name.toLowerCase())) face.dataset.arrived = "true";
      face.title = portrait ? name : `${name} · no card picture`;
      face.setAttribute("aria-label", `${name}: show in the state`);
      const picture = span("otk-svface__pic");
      showFace(picture, portrait);
      face.append(picture, span("otk-svface__name", name));
      return face;
    }),
  );
}

function sceneSection({ record, overrides }, previous) {
  const unit = section("scene", "Scene");
  unit.dataset.svEdit = "";
  $(".otk-sv__sechead", unit).append(verbs());
  const value = (key) => [record.setting?.[key], previous?.record.setting?.[key], overrides.setting?.[key]];
  const [day, wasDay, setDay] = value("days_passed");
  const [time, wasTime, setTime] = value("time");
  const pair = element("div", "otk-sv__pair");
  pair.append(
    item(["setting", "days_passed"], "day", dayText(day), previous ? dayText(wasDay) : null, setDay !== undefined),
    item(["setting", "time"], "time", text(time), previous ? text(wasTime) : null, setTime !== undefined, {
      display: capitalized(text(time)),
    }),
  );
  unit.append(
    item(["setting", "place"], "place", ...said(value("place"), previous), { valueClass: "otk-sv__place" }),
    pair,
  );
  return unit;
}

function worldSection({ record, overrides }, previous) {
  const tracked = Object.entries(record.world ?? {});
  const unit = section("world", "World", tracked.length);
  unit.dataset.svWorld = "";
  if (!tracked.length) unit.append(nothingFound());
  for (const [name, value] of tracked) {
    const was = previous?.record.world?.[name];
    const one = item(
      ["world", name],
      name,
      ...said([value, was, overrides.world?.[name]], previous),
      { withVerbs: true },
    );
    one.dataset.svEdit = "";
    unit.append(one);
  }
  return unit;
}

function castSection({ record, overrides, portraits = {} }, previous) {
  const present = onStage(record);
  const unit = section("cast", "In the scene", present.length);
  const cast = element("div", "otk-sv__cast");
  for (const name of present) {
    const row = element("div", "otk-sv__char");
    row.dataset.svChar = name;
    row.dataset.svEdit = "";
    const face = span(portraits[name] ? "otk-sv__face" : "otk-sv__face otk-sv__face--none");
    face.setAttribute("aria-hidden", "true");
    showFace(face, portraits[name] ?? null);
    const charhead = element("div", "otk-sv__charhead");
    charhead.append(span("otk-sv__name", name), verbs());
    const facts = element("dl", "otk-sv__facts");
    const was = previous?.record.characters?.[name];
    for (const [key, value] of Object.entries(record.characters?.[name] ?? {})) {
      facts.append(fact(name, key, value, was, overrides.characters?.[name]?.[key], previous));
    }
    row.append(face, charhead, facts);
    cast.append(row);
  }
  if (!cast.children.length) cast.append(nothingFound());
  unit.append(cast);
  return unit;
}

/** What a section says while it holds nothing. */
const nothingFound = () => element("p", "otk-note", "Nothing found");

/** A section: its head, and how many it holds where it counts them. */
function section(kind, title, count = null) {
  const unit = element("div", `otk-sv__sec otk-sv__sec--${kind}`);
  const head = element("div", "otk-sv__sechead");
  head.append(span("otk-label", title));
  if (count !== null) head.append(span("otk-sv__count", String(count)));
  unit.append(head);
  return unit;
}

/** A tracked value: its name over it, marked where the last review
    changed it, and, where the author edited it, saying so with the way
    back — drawn as `display` says where it is drawn otherwise than it
    reads. */
function item(path, label, value, was, isSet, options = {}) {
  const { valueClass = "otk-sv__value", withVerbs = false, display = value } = options;
  const one = element("div", "otk-sv__item");
  marked(one, path, value, was, isSet);
  const head = element("div", "otk-sv__line");
  head.append(span("otk-sv__key otk-sv-mark", label), editedMark(path));
  if (withVerbs) head.append(verbs());
  one.append(head, editable(path, display, valueClass));
  return one;
}

/** One of a character's trackers, as `item` is but in the cast's columns. */
function fact(name, key, value, was, set, previous) {
  const path = ["characters", name, key];
  const [drawn, before] = said([value, was?.[key], set], previous);
  const one = element("div", "otk-sv__fact");
  marked(one, path, drawn, before, set !== undefined);
  const term = element("dt", "otk-sv__key otk-sv-mark", key);
  const detail = element("dd");
  detail.append(editable(path, drawn, "otk-sv__value"), editedMark(path));
  one.append(term, detail);
  return one;
}

/** What an edited value says beside itself — shown only where the author
    edited it (`data-set`) — and, open for editing, its revert in its
    place: the edit taken back. */
function editedMark(path) {
  const mark = span("otk-sv__by");
  const revert = element("button", "otk-sv__verb otk-sv__verb--revert", "revert");
  revert.type = "button";
  revert.dataset.svRevert = JSON.stringify(path);
  mark.append(span("otk-sv__edited", "edited"), revert);
  return mark;
}

/** A value as drawn and as it was, from what the record holds, what the
    state before held and what the author set — and whether they set it. */
function said([value, was, set], previous) {
  return [text(value), previous ? text(was) : null, set !== undefined];
}

function marked(node, path, value, was, isSet) {
  node.dataset.svKey = JSON.stringify(path);
  if (was !== null && was !== value) node.dataset.changed = "true";
  if (isSet) node.dataset.set = "you";
}

function editable(path, value, className) {
  const field = element("div", `${className} otk-editable`, value);
  field.contentEditable = "false";
  field.dataset.svField = JSON.stringify(path);
  return field;
}

function verbs() {
  const all = span("otk-sv__verbs");
  for (const verb of ["edit", "save", "cancel"]) {
    all.append(element("button", `otk-sv__verb otk-sv__verb--${verb}`, verb));
  }
  return all;
}

// ---------- faces ----------

// Each picture's face once found, kept in this browser by the picture's
// file, which never changes: a page opened again asks the detector for no
// picture it has seen. The newest `_FACES_KEPT` kept.
const _FACES_KEY = "otaku-faces";
const _FACES_KEPT = 500;

const found = new Map(); // a picture's file → its face, as `findFace` answered or as kept

/** A face drawn in its square: the card's picture at once, whole, then
    cut to its main face once that is known — kept, or found when the page
    is idle; the dashed frame for none. */
async function showFace(node, portrait) {
  if (!portrait) return;
  const url = api.pictures.thumbnail.url(portrait.file);
  node.dataset.svFace = portrait.file;
  node.style.backgroundImage = `url("${url}")`;
  node.style.backgroundRepeat = "no-repeat";
  if (!found.has(portrait.file)) {
    const kept = readFaces()[portrait.file];
    found.set(portrait.file, kept ? Promise.resolve(kept) : faceIn(url, portrait.file));
  }
  const settled = found.get(portrait.file);
  cutToFace(node, null); // whole until the face is known
  const face = await settled;
  // the node may picture someone else by now
  if (node.dataset.svFace === portrait.file) cutToFace(node, face);
}

function cutToFace(node, face) {
  /* The picture in the node, cut to its face's square; whole, from its
     top, where none is known or found. */
  if (!face?.square) {
    node.style.backgroundSize = "cover";
    node.style.backgroundPosition = "center top";
    return;
  }
  const { width, height, square } = face;
  const { left, top, side } = square;
  const at = (start, whole) => (whole === side ? 0 : (start / (whole - side)) * 100);
  node.style.backgroundSize = `${(width / side) * 100}% ${(height / side) * 100}%`;
  node.style.backgroundPosition = `${at(left, width)}% ${at(top, height)}%`;
}

async function faceIn(url, file) {
  /* The picture's face, asked of the detector once the page is idle — it
     loads and runs on the page's own thread — and kept. */
  await whenIdle();
  const picture = new Image();
  picture.src = url;
  try {
    await picture.decode();
  } catch {
    return { width: 0, height: 0, square: null };
  }
  const square = await findFace(picture).catch(() => undefined);
  const face = { width: picture.naturalWidth, height: picture.naturalHeight, square: square ?? null };
  // a detector that failed is asked again on another page, never kept as faceless
  if (square !== undefined) keepFace(file, face);
  return face;
}

function whenIdle() {
  return new Promise((resolve) =>
    "requestIdleCallback" in window ? requestIdleCallback(() => resolve(), { timeout: 3000 }) : setTimeout(resolve, 500),
  );
}

function readFaces() {
  try {
    return JSON.parse(localStorage.getItem(_FACES_KEY) ?? "{}") ?? {};
  } catch {
    return {};
  }
}

function keepFace(file, face) {
  try {
    const kept = readFaces();
    delete kept[file];
    kept[file] = face;
    const files = Object.keys(kept);
    for (const old of files.slice(0, Math.max(0, files.length - _FACES_KEPT))) delete kept[old];
    localStorage.setItem(_FACES_KEY, JSON.stringify(kept));
  } catch {
    // no storage: found again on the next page
  }
}

// ---------- the sheet ----------

const isOpen = () => wrap.dataset.svDrop === "true";

function onClick(event) {
  const target = event.target;
  // a click outside the unit open for editing keeps what was typed in it;
  // one whose press began inside (a selection dragged out) is not outside
  if (editing && !editing.contains(target) && !editing.contains(pressed)) close(editing, true);
  const to = target.closest("[data-sv-drop-to]");
  if (to) {
    unfold(true);
    const row = $$("[data-sv-char]", sheet).find((node) => node.dataset.svChar === to.dataset.svDropTo);
    if (row) {
      requestAnimationFrame(() =>
        scroller.scrollTo({
          top: scroller.scrollTop + row.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 14,
          behavior: "smooth",
        }),
      );
    }
    return;
  }
  if (target.closest("[data-sv-toggle]")) {
    unfold(!isOpen());
    return;
  }
  // an edit taken back: the value as the model said it, `null` in a merge
  // patch on the state's edits — what else was typed in its unit kept
  const revert = target.closest("[data-sv-revert]");
  if (revert) {
    close(revert.closest("[data-editing]"), true, JSON.parse(revert.dataset.svRevert));
    return;
  }
  const verb = target.closest(".otk-sv__verb");
  const unit = verb?.closest("[data-sv-edit]");
  if (unit) {
    if (verb.classList.contains("otk-sv__verb--edit")) open(unit);
    else close(unit, verb.classList.contains("otk-sv__verb--save"));
    return;
  }
  const regen = target.closest("[data-sv-regen]");
  if (regen) {
    // a click while its review runs does nothing
    if (regen.getAttribute("aria-busy") !== "true") review(regen);
    return;
  }
  if (isOpen() && !target.closest(".otk-svwrap, dialog")) unfold(false);
}

function onKey(event) {
  if (event.key !== "Escape") return;
  const unit = event.target.closest?.(".otk-sv [data-editing]");
  if (unit) {
    event.preventDefault();
    event.stopImmediatePropagation();
    close(unit, false);
    return;
  }
  if (!isOpen() || $("dialog[open]")) return;
  unfold(false);
  event.stopImmediatePropagation();
}

/** One unit open for editing: every value in it at once. */
function open(unit) {
  if (editing) close(editing, true);
  editing = unit;
  unit.dataset.editing = "true";
  const fields = $$(".otk-editable", unit);
  for (const field of fields) {
    field.dataset.svText = field.innerText.trim();
    field.contentEditable = "true";
  }
  const first = fields[0];
  if (!first) return;
  first.focus();
  const range = document.createRange();
  range.selectNodeContents(first);
  range.collapse(false);
  const selection = getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
}

/** A unit closed, what changed in it kept as the author's — or given up —
    and the edit at `taken` taken back with it. */
function close(unit, isKept, taken = null) {
  if (!unit) return;
  // only what was typed, as a merge patch on the state's edits
  let patch = {};
  for (const field of $$(".otk-editable", unit)) {
    const typed = field.innerText.trim();
    if (isKept && typed !== field.dataset.svText) {
      const path = JSON.parse(field.dataset.svField);
      patch = laid(patch, path, valueOf(path, typed));
    }
    if (!isKept) field.textContent = field.dataset.svText;
    field.contentEditable = "false";
    delete field.dataset.svText;
  }
  if (taken) patch = laid(patch, taken, null);
  delete unit.dataset.editing;
  if (unit.contains(document.activeElement)) document.activeElement.blur();
  editing = null;
  if (!Object.keys(patch).length) {
    schedule();
    return;
  }
  write(patch);
}

/** The state's edits patched (`api.stories.messages.state.overrides`: a
    merge patch, `null` taking an edit back), the state drawn as it comes
    back — once no unit is open: one opened meanwhile is redrawn as it
    closes. */
async function write(patch) {
  const answer = await api.stories.messages.state.overrides.update(story, shown.state.message_id, patch);
  tell(answer.notice, answer.refused ? "otk-error" : "");
  if (answer.refused) return;
  answers.clear();
  at = undefined;
  if (editing) return;
  draw(answer.value, shown.previous);
  schedule();
}

/** `patch` with `value` laid at `path`, the rest as it was. */
function laid(overrides, [key, ...rest], value) {
  if (!rest.length) return { ...overrides, [key]: value };
  return { ...overrides, [key]: laid(overrides[key] ?? {}, rest, value) };
}

/** What a typed value is written as: the day, by its first number where
    it holds one, as the days passed before it; every other value as typed
    — as the terminal writes it (`screens.state._typed_value`). */
function valueOf(path, typed) {
  if (path.join(".") !== "setting.days_passed") return typed;
  const number = typed.match(/\d+/);
  return number ? Math.max(Number(number[0]) - 1, 0) : typed;
}

/** The state shown made again, `button` busy meanwhile: a review at the
    message it was made at, as the story's reviews read (`api.stories.review`),
    the backend's sentences said as it starts and ends, the state read again. */
async function review(button) {
  if (!shown || story == null) return;
  const id = story;
  button.setAttribute("aria-busy", "true");
  try {
    const started = await api.stories.review.create(id, { message_id: shown.state.message_id });
    tell(started.notice, started.refused ? "otk-error" : "");
    if (started.refused) return;
    for (let left = REVIEW_PATIENCE; left > 0; left--) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      let answer;
      try {
        answer = await api.stories.review.get(id);
      } catch {
        // a failed read is a tick like any other: the server may be busy
        continue;
      }
      if (answer.refused) {
        tell(answer.notice, "otk-error");
        break;
      }
      if (answer.status !== "running") {
        tell(answer.report ?? "", answer.status === "failed" ? "otk-error" : "");
        break;
      }
    }
    refresh();
  } finally {
    button.removeAttribute("aria-busy");
  }
}

/** The sheet unfolded out of the line's rule both ways — its top edge
    rising over the line while its foot travels down — or folded back. */
function unfold(isOpening) {
  if (isOpening && wrap.dataset.svState !== "shown") return;
  if (isOpening) fit();
  for (const toggle of $$("[data-sv-toggle]", wrap)) toggle.setAttribute("aria-expanded", String(isOpening));
  const now = wrap.dataset.svDrop;
  const rule = line.offsetHeight;
  const top = () => parseFloat(getComputedStyle(drop).top) || 0;
  if (isOpening) {
    if (now === "true") return;
    const fromHeight = now === "closing" ? scroller.offsetHeight : 0;
    const fromTop = now === "closing" ? top() : rule;
    wrap.dataset.svDrop = "true";
    for (const node of [scroller, drop]) node.style.transition = "none";
    scroller.style.height = "";
    drop.style.top = "";
    move(fromHeight, scroller.offsetHeight, fromTop, 0, 280, "cubic-bezier(0.2, 0.7, 0.2, 1)");
    return;
  }
  if (now !== "true") return;
  if (editing) close(editing, false);
  const fromTop = top();
  const fromHeight = scroller.offsetHeight;
  wrap.dataset.svDrop = "closing";
  move(fromHeight, 0, fromTop, rule, 220, "cubic-bezier(0.45, 0, 0.75, 0.4)", () => {
    wrap.dataset.svDrop = "false";
  });
}

let run = 0;

function move(fromHeight, toHeight, fromTop, toTop, ms, ease, done) {
  const id = ++run;
  const inside = () => [...scroller.children];
  drop.dataset.moving = "";
  for (const node of [scroller, drop, ...inside()]) node.style.transition = "none";
  scroller.style.height = `${fromHeight}px`;
  drop.style.top = `${fromTop}px`;
  for (const node of inside()) node.style.translate = `0 ${-fromTop}px`;
  void drop.offsetHeight;
  const timing = `${ms}ms ${ease}`;
  scroller.style.transition = `height ${timing}`;
  drop.style.transition = `top ${timing}`;
  for (const node of inside()) {
    node.style.transition = `translate ${timing}`;
    node.style.translate = `0 ${-toTop}px`;
  }
  scroller.style.height = `${toHeight}px`;
  drop.style.top = `${toTop}px`;
  const end = () => {
    if (id !== run) return;
    run++;
    for (const node of [scroller, drop, ...inside()]) node.style.transition = "";
    scroller.style.height = "";
    drop.style.top = "";
    for (const node of inside()) node.style.translate = "";
    delete drop.dataset.moving;
    done?.();
  };
  scroller.addEventListener("transitionend", function ended(event) {
    if (event.target !== scroller || event.propertyName !== "height") return;
    scroller.removeEventListener("transitionend", ended);
    end();
  });
  setTimeout(end, ms + 100);
}

/** The tallest the sheet may grow, as what it holds asks: down to the
    composer, the same space under it as the running head leaves over it. */
function fit() {
  const page = wrap.closest(".otk-page");
  const composer = page && $(".otk-composer", page);
  if (!composer) return;
  const box = page.getBoundingClientRect();
  const top = wrap.getBoundingClientRect().top;
  const gap = (top - box.top) / 2;
  const room = Math.round(composer.getBoundingClientRect().top - gap - top - 1);
  wrap.style.setProperty("--otk-svdrop-max", `${Math.max(160, room)}px`);
}

// ---------- reading a record ----------

/** Who is in the record's scene: its characters section's keys — as the
    backend reads them (`agents.supervisor.state.in_scene`). */
function onStage(record) {
  const characters = record?.characters;
  return characters && typeof characters === "object" ? Object.keys(characters) : [];
}

function text(value) {
  if (typeof value === "string") return value;
  if (typeof value === "number") return String(value);
  return "";
}

/** The story's day as the days passed since it began count it — as the
    terminal draws it (`screens.state._day_text`). */
const dayText = (passed) => (typeof passed === "number" && passed >= 0 ? `Day ${passed + 1}` : text(passed));
