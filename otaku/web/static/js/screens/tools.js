/* The dossier's Tools tab: the story's settings, one switch each — a
   tool the model may use, a reminder the context carries — with the
   one control each governs (where its text rides, on the depth ruler;
   the prompt a setting sends, in its dialog; the notes' display switch) and the
   reminders' texts under their rows. Built by `story` as its fifth tab
   and handed the dossier's `tabNote`, so this module stays below it.

   The backend names each setting and says where it stands; what a
   switch DOES, what the ruler calls a row and what a prompt dialog is
   titled are the page's own words, in the tables below. */

import { api } from "../api/index.js";
import { ask, askWriting, edited, editable, footnote, guard } from "../kit/browser.js";
import { $, element, span, switchButton } from "../kit/dom.js";
import { KEY_MASK } from "./models.js";
import { landed } from "../play/shell.js";

/* What each story setting does, under its name — in the order the
   tab draws them. A caption is the page's own, as the settings slip's
   are (`settings._ABOUT`): the backend names the setting and says
   where it stands, and this says what switching it does. A setting
   without a caption is not drawn — nothing on the page could say what
   it is for. */
const _ABOUT = {
  questions:
    "The narrator may ask you something directly and wait for an answer before going on.",
  web_search: "The narrator may look something up on the internet.",
  system_info: "The narrator may ask for local system facts.",
  notes:
    "The narrator may keep a short note to itself between turns, never played into the story.",
  story_reminder: "Injected into this story with every reply.",
  shared_reminder: "Injected into the story with every reply, common across stories.",
  emulate_text_completion:
    "Only in the story mode. The narrator is told to continue the text from where it ends, " +
    "as a text completion would, instead of answering it.",
};

/* A caption's bold opening, where it has one: the words the caption
   starts with, drawn strong. */
const _LEAD = { emulate_text_completion: "Only in the story mode." };

/* The settings that open a group: a rule stands before each, after the
   first row — the tools, then the reminders, then the canvas's own. */
const _OPENS_GROUP = new Set(["story_reminder", "emulate_text_completion"]);

/* The one setting whose text is not the story's: every story is sent
   the same reminder, read and written at its own endpoint. */
const _SHARED_REMINDER = "shared_reminder";

/* The one setting with a key behind it: the web search key, every
   story's, read and written at its own endpoint. */
const _WEB_SEARCH = "web_search";

/* What a setting injects is named by the backend (`injection_label`,
   lowercase): the ruler's row and the prompt dialog's title capitalise
   it, as this medium wants a title. */
const capitalised = (name) => name.charAt(0).toUpperCase() + name.slice(1);

export async function buildTools(view, pane, tabNote) {
  /* Built once, like the other tabs. Every switch is the story's, so
     a story that does not exist yet has none to show — the same story
     the premise tab makes on its first save. */
  const box = $("[data-features]", pane);
  if (view.subject.id === null) {
    // `backend.errors.NO_STORY_HINT`, copied: no story, no endpoint to ask.
    box.replaceChildren(element("p", "otk-note", "No story yet — send a message first."));
    tabNote(view, "tools", "");
    return;
  }
  const [listed, shared] = await Promise.all([
    api.stories.settings.list(view.subject.id),
    api.sharedReminder.get(),
  ]);
  const settings = listed.map(settingOf);
  const drawn = Object.keys(_ABOUT)
    .map((name) => settings.find((setting) => setting.name === name))
    .filter(Boolean);
  const on = drawn.filter((setting) => setting.enabled).length;
  tabNote(view, "tools", `${on} of ${drawn.length} on`);
  // every row's depth opens the one ruler, which places them all
  const open = () => placement(view, drawn, box);
  const rows = [];
  drawn.forEach((setting, i) => {
    if (i && _OPENS_GROUP.has(setting.name)) rows.push(element("hr", "otk-features__rule"));
    rows.push(feature(view, setting, shared.text, open));
  });
  box.replaceChildren(...rows);
}

function feature(view, setting, sharedText, openPlacement) {
  /* One setting: the switch, its name and what it does, and the one
     control it governs — where its text rides. A reminder carries the
     text itself under the row, a field like every other on this
     dossier; web search has its key behind a button. Off, what the
     switch governs steps back. */
  const box = element("div", "otk-feature");
  box.dataset.on = String(setting.enabled);
  box.dataset.setting = setting.name;
  const head = element("div", "otk-feature__head");
  const toggle = switchButton(setting.label, setting.enabled);
  toggle.onclick = guard(async () => {
    const wanted = toggle.getAttribute("aria-checked") !== "true";
    const answer = await saveSetting(view, setting, { enabled: wanted });
    if (answer.refused) return;
    toggle.setAttribute("aria-checked", String(wanted));
    box.dataset.on = String(wanted);
    // what a tool with something to display draws just changed with it
    if (setting.display_notes !== null && view.inside) await landed("", { redraw: "always" });
  });
  const text = element("span", "otk-feature__text");
  const title = element("span", "otk-feature__title");
  title.append(span("otk-feature__name", setting.label));
  // A second switch the row may carry sits on the name's line, after it.
  if (setting.display_notes !== null) title.append(shownSwitch(view, setting));
  text.append(title, caption(setting.name));
  head.append(toggle, text);
  if (setting.prompt_name || setting.allowed_positions.length) {
    const control = element("span", "otk-feature__control");
    const knobs = element("span", "otk-feature__knobs");
    if (setting.name === _WEB_SEARCH) knobs.append(keyButton(view));
    if (setting.prompt_name) knobs.append(instructionsButton(view, setting));
    if (setting.allowed_positions.length) knobs.append(depthButton(setting, openPlacement));
    control.append(knobs);
    head.append(control);
  }
  box.append(head);
  /* The reminders' texts: the story's own is the setting's `reminder_text`, the
     shared one every story's, saved where it is read. */
  if (setting.name === _SHARED_REMINDER) {
    box.append(
      reminderBody(view, sharedText, (typed) => api.sharedReminder.update({ text: typed })),
    );
  } else if (setting.reminder_text !== null) {
    box.append(
      // the field's editor says a refusal itself: written, not said here
      reminderBody(view, setting.reminder_text, (typed) =>
        writeSetting(view, setting, { reminder_text: typed }),
      ),
    );
  }
  return box;
}

function caption(name) {
  /* What the setting does, under its name — its opening in bold where
     the table gives it one. */
  const note = element("p", "otk-feature__note");
  const lead = _LEAD[name];
  if (lead) note.append(element("strong", "", lead), _ABOUT[name].slice(lead.length));
  else note.textContent = _ABOUT[name];
  return note;
}

function depthButton(setting, openPlacement) {
  /* Where the text rides, read at a glance: a figure in a right-hand
     column the rows line up on, a small head naming it. A click opens
     the ruler, where it is moved. A number names one of the reader's
     messages, counted from the end, and the text goes before it. */
  const button = element("button", "otk-depth");
  button.type = "button";
  button.title = "Click to change where it goes";
  // the head reads lowercase, as a small head over its figure
  const head = setting.labels.position.toLowerCase();
  button.append(span("otk-depth__head", head), span("otk-depth__value"));
  showDepth(button, setting.position);
  button.onclick = guard(openPlacement);
  return button;
}

function showDepth(button, position) {
  button.setAttribute("aria-label", `Injection depth: ${placeName(position)}`);
  $(".otk-depth__value", button).textContent = placeName(position);
}

async function placement(view, settings, features) {
  /* The ruler: one row per setting that rides somewhere, one column
     per place — the system message, then the reader's messages counted
     from the end, the newest last, where nothing may go. The columns
     are the union of the closed lists the backend offers; a row draws
     a dash where its own list has no such place. Built each time it
     opens, from the settings as they stand. */
  const rows = settings.filter((setting) => setting.allowed_positions.length);
  const numbered = [...new Set(rows.flatMap((s) => s.allowed_positions.filter(Number.isInteger)))];
  numbered.sort((a, b) => b - a); // the deepest on the left, the newest message on the right
  const dialog = $('dialog[data-dialog="placement"]');
  const ruler = $("[data-ruler]", dialog);
  ruler.style.setProperty("--otk-ruler-slots", String(numbered.length + 1));
  const head = element("div", "otk-ruler__row otk-ruler__row--head");
  const scale = element("div", "otk-ruler__track");
  scale.append(span("", "sys"), ...numbered.map((n) => span("", nth(n))), span("otk-ruler__last", "last"));
  head.append(element("span"), scale);
  ruler.replaceChildren(head, ...rows.map((setting) => rulerRow(view, setting, numbered, features)));
  await ask("placement");
}

function rulerRow(view, setting, numbered, features) {
  /* One setting on the ruler. A tick moves it there and saves at once;
     the marker drags too, snapping along the track and saving where it
     is let go — a refusal puts it back. An off setting keeps its place,
     drawn hollow. The depth on its row behind follows every move. */
  const name = capitalised(setting.injection_label ?? setting.label);
  const row = element("div", "otk-ruler__row");
  row.dataset.on = String(setting.enabled);
  if (!setting.allowed_positions.includes("system")) row.classList.add("otk-ruler__row--nosys");
  const title = span("otk-ruler__name", name);
  title.append(span("otk-ruler__off", "off"));
  const track = element("div", "otk-ruler__track");
  const ticks = new Map(); // a place → its tick
  const mark = (position) => {
    for (const [at, tick] of ticks) tick.setAttribute("aria-pressed", String(at === position));
  };
  let saving = false;
  const move = guard(async (position) => {
    if (saving || position === setting.position) return;
    saving = true;
    try {
      // `setting.position` comes back where the backend left it
      await saveSetting(view, setting, { position });
      mark(setting.position);
      showDepth($(`.otk-feature[data-setting="${setting.name}"] .otk-depth`, features), setting.position);
    } finally {
      saving = false;
    }
  });
  /* A press-and-drag along the track: the marker snaps to the nearest
     tick as the pointer goes, wherever it goes, and where it is let go
     is saved. A plain click is the tick's own; the click a drag fires
     as the pointer lifts is passed over. An off setting is not moved
     here at all — its ticks are disabled and its track takes no drag —
     as its depth on the tab behind is inert while it is off. */
  let held = null; // while the pointer is down: whether it moved, and where the marker snapped
  let dragged = false;
  const nearest = (x) => {
    let best = setting.position;
    let gap = Infinity;
    for (const [at, tick] of ticks) {
      const box = tick.getBoundingClientRect();
      const away = Math.abs(box.left + box.width / 2 - x);
      if (away < gap) [best, gap] = [at, away];
    }
    return best;
  };
  track.addEventListener("pointerdown", (event) => {
    if (!setting.enabled || event.button !== 0 || held) return;
    event.preventDefault(); // nothing selected along the way
    dragged = false;
    held = { moved: false, at: setting.position };
    const during = new AbortController();
    const { signal } = during;
    document.addEventListener(
      "pointermove",
      (moved) => {
        held.moved = true;
        row.dataset.dragging = "true";
        held.at = nearest(moved.clientX);
        mark(held.at);
      },
      { signal },
    );
    const release = () => {
      during.abort();
      const { moved, at } = held;
      held = null;
      delete row.dataset.dragging;
      if (!moved) return;
      dragged = true;
      move(at);
    };
    document.addEventListener("pointerup", release, { signal });
    document.addEventListener("pointercancel", release, { signal });
  });
  const cell = (position) => {
    if (!setting.allowed_positions.includes(position)) {
      const no = span("otk-ruler__cell otk-ruler__cell--no", "—");
      no.setAttribute("aria-hidden", "true");
      return no;
    }
    const tick = element("button", "otk-ruler__cell");
    tick.type = "button";
    tick.disabled = !setting.enabled;
    tick.setAttribute("aria-label", `${name} at ${placeName(position)}`);
    tick.append(span("otk-ruler__mark"));
    tick.onclick = () => {
      if (dragged) dragged = false;
      else move(position);
    };
    ticks.set(position, tick);
    return tick;
  };
  track.append(cell("system"), ...numbered.map(cell), span("otk-ruler__cell"));
  mark(setting.position);
  row.append(title, track);
  return row;
}

function shownSwitch(view, setting) {
  /* Whether the reader sees what the tool writes — the notes: a second
     switch on the row, its own label beside it. The transcript is read
     again when it moves, since what it draws just changed. */
  const box = element("span", "otk-feature__shown");
  const toggle = switchButton(setting.labels.display_notes, setting.display_notes);
  toggle.onclick = guard(async () => {
    const wanted = toggle.getAttribute("aria-checked") !== "true";
    const answer = await saveSetting(view, setting, { display_notes: wanted });
    if (answer.refused) return;
    toggle.setAttribute("aria-checked", String(wanted));
    if (view.inside) await landed("", { redraw: "always" });
  });
  box.append(toggle, span("otk-feature__shown-label", setting.labels.display_notes));
  return box;
}

function instructionsButton(view, setting) {
  /* The setting's prompt — "Prompt" on the page's button too — edited whole in a
     dialog: one text for every story, read fresh when the dialog opens
     so a hand edit of prompts.toml shows, and written back on Save. */
  const button = element("button", "otk-btn", "Prompt");
  button.type = "button";
  button.onclick = guard(async () => {
    const { text } = await promptOf(setting).get();
    const dialog = $('dialog[data-dialog="instruction"]');
    const field = $("textarea", dialog);
    pagingCaret(field);
    const answer = await askWriting(
      "instruction",
      () => {
        $("[data-title]", dialog).textContent = capitalised(`${setting.injection_label} prompt`);
        field.value = text;
        // Read from the top, and nothing typed by accident: the text
        // starts at its first line and the focus rests on Cancel.
        field.setSelectionRange(0, 0);
        field.scrollTop = 0;
      },
      (choice) => (choice === "save" ? promptOf(setting).update({ text: field.value }) : null),
    );
    if (answer) footnote(view.popup, answer.notice);
  });
  return button;
}

function pagingCaret(field) {
  /* Page Up and Page Down MOVE THE CARET a page of lines, as an editor's
     do — the browser's own scroll the field and leave the caret where it
     was, so the next keystroke lands out of view. A page is the field's
     height in lines; the field scrolls by what the caret moved, so the
     caret keeps its place in the window. Shift extends the selection.
     Wired once per field. */
  if (field.dataset.paging) return;
  field.dataset.paging = "true";
  field.addEventListener("keydown", (event) => {
    if (event.key !== "PageUp" && event.key !== "PageDown") return;
    event.preventDefault();
    const lineHeight = parseFloat(getComputedStyle(field).lineHeight) || 20;
    const page = Math.max(1, Math.floor(field.clientHeight / lineHeight) - 1);
    const lines = field.value.split("\n");
    const backward = field.selectionDirection === "backward";
    const head = backward ? field.selectionStart : field.selectionEnd;
    const anchor = backward ? field.selectionEnd : field.selectionStart;
    const before = field.value.slice(0, head);
    const row = before.split("\n").length - 1;
    const column = head - (before.lastIndexOf("\n") + 1);
    const step = event.key === "PageDown" ? page : -page;
    const target = Math.min(lines.length - 1, Math.max(0, row + step));
    let at = 0;
    for (let i = 0; i < target; i += 1) at += lines[i].length + 1;
    at += Math.min(column, lines[target].length);
    if (event.shiftKey) {
      field.setSelectionRange(Math.min(anchor, at), Math.max(anchor, at), at < anchor ? "backward" : "forward");
    } else {
      field.setSelectionRange(at, at);
    }
    field.scrollTop += (target - row) * lineHeight;
  });
}

/* A position's name is decided below both frontends (`InjectionPosition.text`,
   `store.schema`); this is the rule copied for the page's own drawing. */
function nth(position) {
  const n = position + 1; // 1 → 2nd, 8 → 9th: the reader's newest message is the last
  const suffix = n === 2 ? "nd" : n === 3 ? "rd" : "th";
  return `${n}${suffix}`;
}

function placeName(position) {
  return position === "system" ? "system" : `${nth(position)} last`;
}

function reminderBody(view, text, write) {
  const body = element("div", "otk-feature__body");
  const field = editable("otk-prose otk-prose--read", {
    text,
    save: async (typed) => {
      // nothing is rebuilt: the field shows what it saved, and what the
      // backend said of it is the footnote
      const answer = await write(typed);
      if (!answer.refused) footnote(view.popup, answer.notice);
      return answer;
    },
  });
  field.placeholder = "(nothing yet)";
  body.append(edited(field, ""));
  return body;
}

function keyButton(view) {
  /* The web search key — "Search API key" on the page — in a dialog: ONE box,
     no engine named; the backend tells the engine from the key's shape
     and says which it chose (`backend.app.integrations`). A key that is
     set shows masked, as a provider's does (`models.keyField`); Save
     writes what was typed, and a box emptied of a key forgets it — the
     backend's sentence says which. */
  const button = element("button", "otk-btn", "Search API key");
  button.type = "button";
  button.onclick = guard(async () => {
    const dialog = $('dialog[data-dialog="web-search-key"]');
    const field = $("input", dialog);
    const { has_key: set } = await api.integrations.webSearch.get();
    const key = maskedKey(field, set);
    const answer = await askWriting(
      "web-search-key",
      () => {
        key.arm();
        // A key that is set opens on Cancel, its mask standing: the box is
        // entered to replace the key, not on the way in. With none, the
        // box has the focus, for the key to be pasted.
        field.autofocus = !set;
        $('[data-choice="cancel"]', dialog).autofocus = set;
      },
      (choice) => {
        const typed = choice === "save" ? key.pending() : null;
        // null: the key stands as it was
        return typed === null ? null : api.integrations.webSearch.update({ api_key: typed });
      },
    );
    key.disarm();
    if (answer) footnote(view.popup, answer.notice);
  });
  return button;
}

function maskedKey(input, set) {
  /* The dialog's box over a key that may be set, as a provider's key
     field is (`models.keyField`): masked while a key is set, the mask
     cleared on entering the box so a new key can be typed, and put back
     on leaving it with none typed. Delete or Backspace on the bare box
     marks the key to be FORGOTTEN, the box captioned so; typing a key
     instead replaces it. */
  const wired = new AbortController();
  const on = (type, handler) => input.addEventListener(type, handler, { signal: wired.signal });
  // the markup's own placeholder, which a forgotten key's caption stands in for
  input.dataset.rest ??= input.placeholder;
  const mask = () => {
    input.value = KEY_MASK;
    input.dataset.mask = "yes";
  };
  const forget = () => {
    delete input.dataset.mask;
    input.value = "";
    input.dataset.forget = "yes";
    input.placeholder = "cleared";
  };
  const keep = () => {
    delete input.dataset.forget;
    input.placeholder = input.dataset.rest;
  };
  return {
    arm() {
      delete input.dataset.mask;
      input.value = "";
      keep();
      if (!set) return;
      mask();
      on("focus", () => {
        if (!input.dataset.mask) return;
        delete input.dataset.mask;
        input.value = "";
      });
      on("blur", () => {
        if (!input.value && !input.dataset.forget) mask();
      });
      on("keydown", (event) => {
        if (event.key !== "Delete" && event.key !== "Backspace") return;
        // erasing typed characters is ordinary editing; the bare box is
        // where the key itself is meant
        if (input.value && !input.dataset.mask) return;
        event.preventDefault();
        forget();
      });
      on("input", () => {
        if (input.value) keep();
      });
    },
    disarm() {
      wired.abort();
    },
    /** What Save writes: the key typed, "" for one forgotten — or for an
        empty box over no key, as before — and null while the key stands. */
    pending() {
      if (input.dataset.forget) return "";
      if (input.dataset.mask) return null;
      if (set && !input.value.trim()) return null;
      return input.value;
    },
  };
}

async function saveSetting(view, setting, fields) {
  /* One field of one setting written (`writeSetting`), and what the
     backend says of it the footnote. */
  const answer = await writeSetting(view, setting, fields);
  footnote(view.popup, answer.notice, answer.refused);
  return answer;
}

async function writeSetting(view, setting, fields) {
  /* One field of one setting — its switch (`enabled`), or a value under
     the name the setting holds it by — the rest left as it stands; a
     refusal keeps the control where it was. */
  const { enabled, ...values } = fields;
  const body = enabled === undefined ? { values } : { enabled };
  const answer = await api.stories.settings.update(view.subject.id, setting.name, body);
  if (!answer.refused) Object.assign(setting, fields);
  return answer;
}

/** A setting as this tab draws it, the values it holds beside its
    switch each under its own name, null for one it has not: where its
    text rides and the places it may take, each as its plain value —
    "system" or a count from 1 — as the tab compares and writes them
    (the names are `placeName`'s); whether the notes are shown; the
    story reminder's text; and what each value is called (`labels`). */
function settingOf(row) {
  const byName = Object.fromEntries(row.values.map((held) => [held.name, held]));
  const { position, display_notes: display, reminder_text: reminder } = byName;
  return {
    ...row,
    labels: Object.fromEntries(row.values.map((held) => [held.name, held.label])),
    position: position?.value.value ?? null,
    allowed_positions: position?.choices.map((each) => each.value) ?? [],
    display_notes: display?.value ?? null,
    reminder_text: reminder?.value ?? null,
  };
}

/** Where a setting's prompt is kept: its tool's, by the tool's name, or —
    a setting that switches no tool on — the one it names. */
function promptOf(setting) {
  return setting.tool !== null
    ? {
        get: () => api.tools.prompt.get(setting.tool),
        update: (fields) => api.tools.prompt.update(setting.tool, fields),
      }
    : {
        get: () => api.prompts.get(setting.prompt_name),
        update: (fields) => api.prompts.update(setting.prompt_name, fields),
      };
}
