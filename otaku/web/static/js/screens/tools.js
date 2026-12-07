/* The dossier's Tools and Agents tabs: the story's settings — on the
   first the reminders the context carries and the tools the model may
   use, on the second the agents at work on the story — as Scenes and
   Cast are laid out: an index, a lamp each; the one picked read in full,
   its switch and what it governs (the notes' display, a reminder's text,
   the supervisor's lists, the prompt it sends, in its dialog, and where
   its text rides, on its ruler); and on Tools the request in the margin,
   a ladder with each setting on its rung. Built by `story` as its last
   two tabs and handed the dossier's `tabNote`, so this module stays
   below it.

   The backend names each setting and says where it stands; what a
   switch DOES, what the index calls a setting and what a prompt dialog
   is titled are the page's own words, in the tables below. */

import { api } from "../api/index.js";
import { askWriting, edited, editable, footnote, guard } from "../kit/browser.js";
import { $, $$, element, span, switchButton } from "../kit/dom.js";
import { ago } from "../kit/format.js";
import { KEY_MASK } from "./models.js";
import { landed } from "../play/shell.js";
import { refresh as refreshState } from "../play/state.js";

/* What each story setting does, under its name — in the order the
   tab draws them. A caption is the page's own, as the settings slip's
   are (`settings._ABOUT`): the backend names the setting and says
   where it stands, and this says what switching it does — the terminal
   keeps the same table (`terminal/screens/dossier/tools.py`), but for
   the illustrator, the page's alone: the terminal has no door to it. A
   setting without a caption is not drawn — nothing on the page could say
   what it is for. */
const _ABOUT = {
  supervisor: "Follows the story's state after each reply and tracks:",
  illustrator:
    "Draws a picture of the scene on demand: a prompt model generates a prompt first, then the " +
    "drawing engine draws it.",
  extractor:
    "Reads the story and creates two-level summaries — per scene and rollup. Finds " +
    "story characters and writes their first-view journals per scene.",
  warm_up:
    "Speeds up the model's next reply by refreshing its cache when it goes stale. " +
    "Local models only.\n" +
    "\n" +
    "It runs:\n" +
    "- after the extractor agent finishes;\n" +
    "- after a reply, when the next request is going to replace older messages with more " +
    "scene summaries.",
  story_reminder: "Injected into this story with every reply.",
  shared_reminder: "Injected into the story with every reply, common across stories.",
  questions:
    "The narrator may ask you something directly and wait for an answer before going on.",
  web_search: "The narrator may look something up on the internet.",
  system_info: "The narrator may ask for local system facts.",
  notes:
    "The narrator may keep a short note to itself between turns, never played into the story.",
  emulate_text_completion:
    "Only in the story mode. The narrator is told to continue the text from where it ends, " +
    "as a text completion would, instead of answering it.",
};

/* What an agent does, over its caption: the first line of its own
   docstring, as the terminal's tab has it (`_INTRO` there). The settings
   it names are the Agents tab's; every other is the Tools tab's. */
const _INTRO = {
  supervisor: "The agent tracks the story's short-term memory.",
  illustrator: "The agent generates drawings for the story.",
  extractor: "The agent distils lore into long-term memory.",
  warm_up: "The agent prefills the KV cache for the next user turn.",
};
const _AGENTS = new Set(Object.keys(_INTRO));

/* An agent's line's words drawn strong: what it keeps or makes. */
const _INTRO_BOLD = {
  supervisor: "short-term memory",
  illustrator: "generates drawings",
  extractor: "long-term memory",
  warm_up: "prefills the KV cache",
};

/* An agent's name where the status line spells it otherwise
   (`api.app.status`). */
const _STATUS_NAME = { warm_up: "warm-up" };

/* What the index and the ladder call a setting where it is not what it
   injects: an agent by its own name, and the canvas's instruction by
   what it makes of the wire. */
const _SHORT = {
  supervisor: "Supervisor",
  illustrator: "Illustrator",
  extractor: "Extractor",
  warm_up: "Warm-up",
  emulate_text_completion: "Text completion",
};

/* A caption's words drawn strong, where it has some, wherever they
   stand in it. */
const _BOLD = {
  emulate_text_completion: "Only in the story mode.",
  warm_up: "Local models only.",
};

/* The last place in the request, after the reader's newest message:
   where no setting here may go, drawn on the rulers and the ladder as
   such. */
const _LAST = 0;

/* Where the supervisor's state rides, before the reader's newest message,
   on the ladder while the supervisor is on — the backend's place for it
   (`StorySettingSupervisor.injection`), copied. */
const _STATE_PLACE = 1;

/* The illustrator's texts, sent with every picture of the story: what is
   added to each, and what each is drawn without. Under the backend's
   labels for them. */
const _PICTURE_TEXTS = ["prompt_addon", "negative_prompt"];

/* The texts the tab draws beside a reminder's: lists of items parted by
   commas — the supervisor's two trackers — each under the page's own
   words for it, its example standing in for it while it is empty. */
const _LISTS = {
  world_trackers: { title: "What to track in the world", example: "e.g. the weather, who holds the key" },
  character_trackers: { title: "What to track per character", example: "e.g. health, mood" },
};

/* The one setting whose text is not the story's: every story is sent
   the same reminder, read and written at its own endpoint. */
const _SHARED_REMINDER = "shared_reminder";

/* The one setting with a key behind it: the web search key, every
   story's, read and written at its own endpoint. */
const _WEB_SEARCH = "web_search";

/* What a setting injects is named by the backend (`injection_label`,
   lowercase): the index, the ladder and the prompt dialog's title
   capitalise it, as this medium wants a title. */
const capitalised = (name) => name.charAt(0).toUpperCase() + name.slice(1);

/** The Agents tab: the agents at work on the story — opened on the one
    `target` names, else the first. */
export const buildAgents = (view, pane, tabNote, target = null) =>
  build(view, pane, tabNote, "agents", (name) => _AGENTS.has(name), target);

/** The Tools tab: the reminders, the tools and the canvas's own. */
export const buildTools = (view, pane, tabNote, target = null) =>
  build(view, pane, tabNote, "tools", (name) => !_AGENTS.has(name), target);

async function build(view, pane, tabNote, tab, isDrawn, target) {
  /* Built once, like the other tabs, as Scenes and Cast are: the
     settings in an index, a lamp each; the one picked read in full on
     the page; and, on Tools, the request drawn in the margin as a
     ladder, each setting on the rung it is sent at. Every switch is the
     story's, so a story that does not exist yet has none to show — the
     same story the premise tab makes on its first save. */
  const index = $("[data-index]", pane);
  const reading = $("[data-reading]", pane);
  const ladder = $("[data-ladder]", pane);
  const facts = $("[data-agent-facts]", pane);
  // a story's request to draw, or its agents' facts, else none
  for (const margin of [ladder, facts]) if (margin) margin.hidden = view.subject.id === null;
  if (view.subject.id === null) {
    // `backend.errors.NO_STORY_HINT`, copied: no story, no endpoint to ask.
    index.replaceChildren();
    reading.replaceChildren(element("p", "otk-note", "No story yet — send a message first."));
    tabNote(view, tab, "");
    return;
  }
  const [listed, shared] = await Promise.all([
    api.stories.settings.list(view.subject.id),
    api.sharedReminder.get(),
  ]);
  const settings = listed.map(settingOf);
  const isSupervisorOn = Boolean(settings.find((setting) => setting.name === "supervisor")?.enabled);
  const drawn = Object.keys(_ABOUT)
    .filter(isDrawn)
    .map((name) => settings.find((setting) => setting.name === name))
    .filter(Boolean);
  /* The places the rulers and the ladder show: the system message, then
     the reader's messages counted from the end, the deepest first —
     every place a setting here may take — and last, where none of them
     may go. */
  const numbered = [
    ...new Set([_STATE_PLACE, ...drawn.flatMap((setting) => setting.allowed_positions.filter(Number.isInteger))]),
  ];
  numbered.sort((a, b) => b - a);
  const places = ["system", ...numbered, _LAST];
  const chosen = drawn.some((setting) => setting.name === target) ? target : (drawn[0]?.name ?? null);
  const shown = { view, tab, tabNote, drawn, places, index, ladder, facts, chosen, isSupervisorOn };
  // the ladder follows the supervisor's switch, flipped on the Agents tab
  if (ladder) {
    view.supervisorSwitched = (isOn) => {
      shown.isSupervisorOn = isOn;
      drawLadder(shown);
    };
  }
  // a tab already up takes a target in place, as the others do
  view.select[tab] = (name) => {
    if (shown.pages.has(name)) pick(shown, name);
  };
  shown.pages = new Map(drawn.map((setting) => [setting.name, settingPage(shown, setting, shared.text)]));
  reading.replaceChildren(...shown.pages.values());
  redraw(shown);
}

/** The index, each page's standing and the ladder, as the settings
    stand — after a pick, a switch, a move. */
function redraw(shown) {
  const { view, tab, tabNote, drawn, index, ladder } = shown;
  const supervisor = drawn.find((setting) => setting.name === "supervisor");
  if (supervisor) view.supervisorSwitched?.(supervisor.enabled);
  const count = `${drawn.filter((setting) => setting.enabled).length} of ${drawn.length} on`;
  tabNote(view, tab, count);
  const head = element("div", "otk-index__head");
  head.append(span("otk-label", tab === "agents" ? "Agents" : "Tools"), span("otk-index__sub otk-push", count));
  const list = element("div", "otk-index__list");
  for (const setting of drawn) {
    const item = element("button", "otk-index__item otk-toolrow");
    item.type = "button";
    item.dataset.on = String(setting.enabled);
    if (setting.name === shown.chosen) item.setAttribute("aria-selected", "true");
    const title = span("otk-index__title");
    title.append(span("otk-toolrow__lamp"), shortName(setting));
    item.append(title, span("otk-index__sub", standing(setting)));
    item.onclick = () => pick(shown, setting.name);
    list.append(item);
  }
  index.replaceChildren(head, list);
  for (const setting of drawn) showStanding(shown.pages.get(setting.name), setting);
  if (ladder) drawLadder(shown);
  if (shown.facts && shown.chosen) guard(drawFacts)(shown);
}

function pick(shown, name) {
  shown.chosen = name;
  shown.view.keep(shown.tab, name); // the dossier opens on it next time
  for (const [each, page] of shown.pages) page.hidden = each !== name;
  redraw(shown);
}

/** What the index and the ladder call a setting: the page's own word
    for it (`_SHORT`), else what it injects, capitalised, else its name. */
const shortName = (setting) => _SHORT[setting.name] ?? capitalised(setting.injection_label ?? setting.label);

/** Where a setting stands, as its index row says it: on or off, and
    where its text is sent where it is sent anywhere. */
function standing(setting) {
  const state = setting.enabled ? "on" : "off";
  return setting.position === null ? state : `${state} · ${placeName(setting.position)}`;
}

function showStanding(page, setting) {
  page.dataset.on = String(setting.enabled);
  $(".otk-toolpage__state", page).textContent = setting.enabled ? "on" : "off";
  $("[data-feature-switch]", page).setAttribute("aria-checked", String(setting.enabled));
  const where = $("[data-tool-where]", page);
  if (where) where.textContent = `sent ${placeName(setting.position)}`;
  for (const cell of $$(".otk-toolruler__cell", page)) markCell(cell, cell.dataset.place === String(setting.position));
}

function settingPage(shown, setting, sharedText) {
  /* One setting in full: what kind it is and where it is sent, its name
     and its switch, what it does — then, each in a section of its own,
     what it governs: the notes' display, its text, the supervisor's
     lists, the prompt it sends, the web search key, and where it goes in
     the request. Off, the sections step back. */
  const { view } = shown;
  const page = element("div", "otk-feature otk-toolpage");
  page.dataset.setting = setting.name;
  page.hidden = setting.name !== shown.chosen;
  const isReminder = setting.reminder_text !== null || setting.name === _SHARED_REMINDER;
  const label = span("otk-label otk-label--accent", _AGENTS.has(setting.name) ? "Agent" : isReminder ? "Injection" : "Tool");
  if (setting.position !== null) {
    const where = span("");
    where.dataset.toolWhere = "";
    label.append(" · ", where);
  }
  const toggle = switchButton(setting.label, setting.enabled);
  toggle.dataset.featureSwitch = "";
  toggle.onclick = guard(async () => {
    const answer = await saveSetting(view, setting, { enabled: !setting.enabled });
    if (answer.refused) return;
    redraw(shown);
    // what a tool with something to display draws just changed with it
    if (setting.display_notes !== null && view.inside) await landed("", { redraw: "always" });
  });
  const control = span("otk-toolpage__switch");
  control.append(toggle, span("otk-toolpage__state"));
  const title = element("div", "otk-toolpage__title");
  title.append(element("h3", "otk-reading__title", setting.label), control);
  page.append(label, title, caption(setting));
  if (setting.display_notes !== null) page.append(section("", shownSwitch(view, setting)));
  /* The reminders' texts: the story's own is the setting's `reminder_text`, the
     shared one every story's, saved where it is read. */
  if (setting.name === _SHARED_REMINDER) {
    page.append(
      section(
        "The reminder",
        reminderField(view, sharedText, (typed) => api.sharedReminder.update({ text: typed })),
      ),
    );
  } else if (setting.reminder_text !== null) {
    page.append(
      section(
        "The reminder",
        // the field's editor says a refusal itself: written, not said here
        reminderField(view, setting.reminder_text, (typed) =>
          writeSetting(view, setting, { reminder_text: typed }),
        ),
      ),
    );
  }
  // the supervisor's lists of items
  for (const held of setting.lists) page.append(section(_LISTS[held.name].title, listField(view, setting, held)));
  // the illustrator's texts, sent with every picture
  if (setting.name === "illustrator") {
    for (const name of _PICTURE_TEXTS) {
      const held = setting.values.find((value) => value.name === name);
      if (!held) continue;
      page.append(
        section(
          setting.labels[name],
          reminderField(view, held.value, (typed) => writeSetting(view, setting, { [name]: typed }), ""),
        ),
      );
    }
  }
  if (setting.prompt_name) {
    page.append(
      section(
        "What the narrator is told",
        element("p", "otk-note", "The prompt that explains the tool, sent while it is on."),
        instructionsButton(view, setting),
      ),
    );
  }
  if (setting.name === _WEB_SEARCH) page.append(section("", keyButton(view)));
  if (setting.allowed_positions.length) {
    page.append(
      section(
        "Where it goes in the request",
        ruler(shown, setting),
        element("p", "otk-note", "Click a place, or drag the mark along the ruler; the ladder follows."),
      ),
    );
  }
  return page;
}

/** A section of a setting's page: its head, where it has one, over
    what it holds. */
function section(head, ...parts) {
  const box = element("div", "otk-toolpage__sec");
  if (head) box.append(span("otk-label", head));
  box.append(...parts);
  return box;
}

function ruler(shown, setting) {
  /* Where the setting's text is sent, and the control that moves it: a
     click on a place, or a drag of the mark that snaps to the places it
     may take, saved where it is let go — a refusal puts it back. A place
     it may not take is a dash. An off setting's ruler is not moved. */
  const name = shortName(setting);
  const track = element("div", "otk-toolruler");
  track.setAttribute("role", "group");
  track.setAttribute("aria-label", `Where ${name} goes`);
  track.style.gridTemplateColumns = `repeat(${shown.places.length}, minmax(0, 1fr))`;
  const cells = new Map(); // a place it may take → its cell
  for (const place of shown.places) {
    const allowed = setting.allowed_positions.includes(place);
    const cell = element(allowed ? "button" : "span", allowed ? "otk-toolruler__cell" : "otk-toolruler__cell otk-toolruler__cell--no");
    cell.dataset.place = String(place);
    cell.append(span("otk-toolruler__mark"), span("otk-toolruler__label", rulerName(place)));
    if (allowed) {
      cell.type = "button";
      cell.setAttribute("aria-label", `Send ${name} ${placeName(place)}`);
      cell.onclick = () => move(place);
      cells.set(place, cell);
    } else {
      cell.setAttribute("aria-hidden", "true");
    }
    track.append(cell);
  }
  let saving = false;
  const move = guard(async (place) => {
    if (saving || place === setting.position || !setting.enabled) return;
    saving = true;
    try {
      // `setting.position` comes back where the backend left it
      await saveSetting(shown.view, setting, { position: place });
      redraw(shown);
    } finally {
      saving = false;
    }
  });
  const mark = (place) => {
    for (const [at, cell] of cells) markCell(cell, at === place);
  };
  const nearest = (x) => {
    let best = setting.position;
    let gap = Infinity;
    for (const [at, cell] of cells) {
      const box = cell.getBoundingClientRect();
      const away = Math.abs(box.left + box.width / 2 - x);
      if (away < gap) [best, gap] = [at, away];
    }
    return best;
  };
  /* A press-and-drag along the ruler: the mark snaps to the nearest
     place as the pointer goes, and where it is let go is saved. The
     click a drag fires as the pointer lifts is passed over. */
  let dragged = false;
  track.addEventListener("pointerdown", (event) => {
    if (!setting.enabled || event.button !== 0) return;
    event.preventDefault(); // nothing selected along the way
    dragged = false;
    let at = setting.position;
    track.dataset.dragging = "";
    const during = new AbortController();
    const { signal } = during;
    document.addEventListener(
      "pointermove",
      (moved) => {
        dragged = true;
        at = nearest(moved.clientX);
        mark(at);
      },
      { signal },
    );
    const release = () => {
      during.abort();
      delete track.dataset.dragging;
      if (dragged) move(at);
    };
    document.addEventListener("pointerup", release, { signal });
    document.addEventListener("pointercancel", release, { signal });
  });
  track.addEventListener("click", (event) => {
    if (!dragged) return;
    dragged = false;
    event.stopPropagation();
  }, true);
  return track;
}

/** A ruler's place marked as where the text is sent, or not. */
function markCell(cell, isCurrent) {
  if (isCurrent) cell.setAttribute("aria-current", "true");
  else cell.removeAttribute("aria-current");
}

/** The request top to bottom, the system message to the last of the
    reader's messages: each setting a chip on the rung it is sent at, an
    off one dotted, keeping its place; the one picked marked; and on the
    rung it rides at, while the supervisor is on, its state — not a
    setting of this tab, so a label rather than a button. */
function drawLadder(shown) {
  const placed = shown.drawn.filter((setting) => setting.position !== null);
  const rungs = shown.places.map((place) => {
    const here = placed.filter((setting) => setting.position === place);
    const isStateHere = place === _STATE_PLACE && shown.isSupervisorOn;
    const rung = element(
      "div",
      here.length || isStateHere ? "otk-toolladder__rung" : "otk-toolladder__rung otk-toolladder__rung--empty",
    );
    const chips = span("otk-toolladder__tools");
    for (const setting of here) {
      const chip = element("button", "otk-toolladder__chip", shortName(setting));
      chip.type = "button";
      // its name again, for the stylesheet to hold the chip at its bold width
      chip.dataset.text = shortName(setting);
      chip.dataset.on = String(setting.enabled);
      if (setting.name === shown.chosen) chip.setAttribute("aria-selected", "true");
      chip.onclick = () => pick(shown, setting.name);
      chips.append(chip);
    }
    if (isStateHere) {
      const state = span("otk-toolladder__chip", "Supervisor info");
      state.dataset.text = "Supervisor info";
      state.dataset.on = "true";
      chips.append(state);
    }
    rung.append(span("otk-toolladder__where", placeName(place)), span("otk-toolladder__line"), chips);
    return rung;
  });
  $("[data-ladder-rungs]", shown.ladder).replaceChildren(...rungs);
}

/** What the Agents tab's margin says of the agent picked, read as it is
    picked: the model it asks, where it stands, and what it last did —
    the extractor how far it has read and its last pass, the supervisor
    its newest state and its last review this launch, the illustrator its
    last picture this launch. */
async function drawFacts(shown) {
  const { view, facts } = shown;
  const story = view.subject.id;
  const name = shown.chosen;
  const asked = (shown.factsAsked = (shown.factsAsked ?? 0) + 1);
  const [app, status, own] = await Promise.all([
    api.app.get(),
    api.app.status.get(),
    name === "extractor"
      ? Promise.all([api.stories.lore.get(story), api.stories.extraction.get(story)])
      : name === "supervisor"
        ? Promise.all([api.stories.state.get(story), api.stories.review.get(story)])
        : name === "illustrator"
          ? Promise.all([api.stories.illustrator.get(story)])
          : [],
  ]);
  if (asked !== shown.factsAsked) return;
  const spec = (model) => (model ? `${model.provider}/${model.listed_name}` : "");
  const writing = spec(app.model);
  const setting = shown.drawn.find((each) => each.name === name);
  // the story's own model of the agent's: the supervisor's `model`, the illustrator's `prompt_model`
  const modelName = name === "illustrator" ? "prompt_model" : "model";
  const storyModel = setting.values.find((value) => value.name === modelName)?.value ?? "";
  // the agent's own model, where it asks one other than the writing model —
  // the terminal's twin is `dossier/tools.py`'s `_agent_models`
  const ownModel =
    name === "extractor" ? spec(app.models.extraction) : ["supervisor", "illustrator"].includes(name) ? storyModel : "";
  const model = ownModel !== writing ? ownModel : "";
  // what the illustrator's pictures are drawn with: the story's own, else
  // the one kept for the stories that name none
  const drawingModel =
    name === "illustrator"
      ? setting.values.find((value) => value.name === "drawing_model")?.value || spec(app.models.drawing)
      : "";
  const standing = status.agents?.[_STATUS_NAME[name] ?? name];
  const lines = [
    // the illustrator's model writes what to draw, not the picture
    marginFact(name === "illustrator" ? "prompt model" : "model", model || "uses the writing model", {
      isMono: Boolean(model),
    }),
    name === "illustrator" &&
      marginFact("drawing model", drawingModel || "none chosen", { isMono: Boolean(drawingModel) }),
    standing && marginFact("status", [standing.state, standing.message].filter(Boolean).join(" · ")),
  ];
  if (name === "extractor") {
    const [lore, pass] = own;
    if (!lore.refused) {
      const read = lore.extracted_up_to ? `message ${lore.extracted_up_to} of ${lore.message_count}` : "nothing yet";
      lines.push(marginFact("read up to", read));
    }
    if (!pass.refused) lines.push(marginFact("last pass", pass.report ?? pass.status));
  }
  if (name === "supervisor") {
    const [state, review] = own;
    if (!state.refused) lines.push(marginFact("newest state", ago(state.updated_at)));
    if (!review.refused) lines.push(marginFact("last review", review.report ?? review.status));
  }
  if (name === "illustrator") {
    const [work] = own;
    if (!work.refused) lines.push(marginFact("last picture", work.report ?? work.status));
  }
  facts.replaceChildren(...lines.filter(Boolean));
}

function marginFact(key, value, { isMono = false } = {}) {
  const box = element("div", "otk-margin__fact");
  box.append(
    span("otk-margin__key", key),
    element("p", isMono ? "otk-margin__value otk-margin__value--mono" : "otk-margin__value", value),
  );
  return box;
}

function caption(setting) {
  /* What the setting does, under its name — an agent's own line first,
     words in bold where the table gives them, and, for flags it holds
     together, the ones on, named after it: the sections the supervisor
     follows, not offered here to change. */
  const note = element("p", "otk-feature__note");
  if (_INTRO[setting.name]) appendStrong(note, `${_INTRO[setting.name]}\n\n`, _INTRO_BOLD[setting.name]);
  const on = setting.flags.flatMap((group) =>
    group.choices.filter((flag) => group.value[flag.name]).map((flag) => lowered(flag.label)),
  );
  const about = on.length ? `${_ABOUT[setting.name]} ${listed(on)}.` : _ABOUT[setting.name];
  appendStrong(note, about, _BOLD[setting.name]);
  return note;
}

// a text appended to `box`, its words `bold` drawn strong where it holds them
function appendStrong(box, text, bold) {
  const at = bold ? text.indexOf(bold) : -1;
  if (at >= 0) box.append(text.slice(0, at), element("strong", "", bold), text.slice(at + bold.length));
  else box.append(text);
}

// a label inside a sentence, as the sentence reads it
const lowered = (label) => label.charAt(0).toLowerCase() + label.slice(1);

// items as a sentence lists them: "a", "a and b", "a, b and c"
const listed = (items) =>
  items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;

function listField(view, setting, held) {
  /* A list of items a setting holds, parted by commas (or lines), its
     example standing in for it while it is empty. The field's editor says
     a refusal itself. */
  const field = editable("otk-prose otk-prose--read", {
    text: held.value,
    save: async (typed) => {
      const answer = await writeSetting(view, setting, { [held.name]: typed });
      if (!answer.refused) footnote(view.popup, answer.notice);
      return answer;
    },
  });
  field.placeholder = _LISTS[held.name].example;
  return edited(field, "comma-separated");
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
  if (position === "system") return "system";
  return position === _LAST ? "last" : `${nth(position)} last`;
}

/** A place as the ruler labels it, short: "sys", "3rd", "last". */
function rulerName(position) {
  if (position === "system") return "sys";
  return position === _LAST ? "last" : nth(position);
}

function reminderField(view, text, write, name = "reminder") {
  /* A text the setting holds, edited in place under its verbs — named
     `name` beside them, "" for none. */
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
  return edited(field, name);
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
  if (answer.refused) return answer;
  Object.assign(setting, fields);
  // the state over the transcript reads the supervisor's switch and sections
  refreshState();
  return answer;
}

/** A setting as this tab draws it, the values it holds beside its
    switch each under its own name, null for one it has not: where its
    text rides and the places it may take, each as its plain value —
    "system" or a count from 1 — as the tab compares and writes them
    (the names are `placeName`'s); whether the notes are shown; the
    story reminder's text; what each value is called (`labels`); and,
    as they come, the flags it holds together (`flags`) and its lists
    of items (`lists`). */
function settingOf(row) {
  const byName = Object.fromEntries(row.values.map((held) => [held.name, held]));
  const { position, display_notes: display, reminder_text: reminder } = byName;
  const isFlags = (held) =>
    held.choices.length > 0 && held.choices.every((choice) => typeof choice === "object" && "name" in choice);
  return {
    ...row,
    labels: Object.fromEntries(row.values.map((held) => [held.name, held.label])),
    position: position?.value.value ?? null,
    allowed_positions: position?.choices.map((each) => each.value) ?? [],
    display_notes: display?.value ?? null,
    reminder_text: reminder?.value ?? null,
    flags: row.values.filter(isFlags),
    lists: row.values.filter((held) => held.name in _LISTS),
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
