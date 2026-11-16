/* The reports: the context preview as a reading panel — the request as
   a document, its stages as live figures over the wire itself — and
   usage, balance and info as docket slips. Every number and every
   sentence in them is the backend's (`backend.app.reports`); which shape
   carries it is the design's.

   A slip is figures on dotted leaders, ruled where the reader should
   stop: a double rule under what is totalled, a hairline between
   blocks. Nothing here composes prose about the product. */

import { api } from "../api/index.js";
import { footnote, guard, popups } from "../kit/browser.js";
import { $, $$, element, span } from "../kit/dom.js";
import { count } from "../kit/format.js";
import * as held from "../play/held.js";

/* What the backend says where a report needs a story and there is none —
   COPIED, as the page has no story to ask (`backend.errors.NO_STORY_HINT`). */
const _NO_STORY = "No story yet — send a message first.";

/* The usage report's two scopes, a tab each — the backend's own
   (`backend.app.reports.USAGE_SCOPES`), copied: the answer names the
   scope it covers, and the page offers the other. */
const _SCOPES = [
  { key: "", label: "this story" },
  { key: "all", label: "all stories" },
];

/* The kind of band a section of the request is drawn in, by where its
   last part comes from — a header leads the group it heads: its word in
   the gutter, its modifier, what it says to a screen reader. Messages
   are drawn bare; the summary's pieces in its fold (`_SUMMARY`). */
const _BANDS = {
  system: { word: "system", modifier: "system", label: "The system message" },
  card_message: { word: "card", modifier: "card", label: "A character card" },
  injection: { word: "injection", modifier: "", label: "Injected by a tool" },
  pinned_message: { word: "pinned", modifier: "pinned", label: "A pinned message, kept verbatim" },
};
const _SUMMARY = new Set(["helper", "history", "scene"]);

// ---------- context: the request as a document ----------

// A row's name is the backend's lowercase name of the text placed, capitalised for a row.
const capitalised = (name) => name.charAt(0).toUpperCase() + name.slice(1);

export async function openContext() {
  const popup = popups.get("/context");
  const body = $("[data-context]", popup);
  // The panel is up before its data: a click must answer NOW, and the
  // modal keeps further clicks from queueing screens behind it.
  if (!popup.open) {
    body.replaceChildren();
    footnote(popup, "");
    popup.showModal();
  }
  const story = held.story();
  const preview =
    story === null ? { notice: _NO_STORY, refused: true } : await api.stories.context.get(story);
  /* The one report whose refusal carries the FIX: a context that
     cannot fit says what to shrink. Shown IN the panel the reader
     opened — behind the modal is where a sentence goes unread — and
     this refusal fires exactly when the reader most needs the panel. */
  if (preview.refused) {
    body.replaceChildren(element("p", "otk-note", preview.notice));
    footnote(popup, "");
    body.focus();
    return;
  }
  const shape = preview.shape;

  const summary = element("div", "otk-context__summary");
  const lead = element("span", "otk-context__lead");
  lead.append(
    span("otk-context__figure", `~${count(shape.total_tokens)}`),
    span("otk-label", "tokens projected"),
  );
  summary.append(lead, span("otk-meta", `${shape.used}% of ${count(shape.limit)}`));
  summary.append(
    span("otk-meta otk-push", `${shape.kept} ${shape.kept === 1 ? "message" : "messages"} verbatim`),
  );

  const head = element("div", "otk-v otk-v--lg");
  head.append(summary, stages(shape));
  if (preview.cards.length) {
    /* The character cards the request carries, listed as the injections
       are: the name each came in under, what it costs with its portrait
       counted — no place: a card rides where the story brought it in. */
    const rows = preview.cards.map((card) => ({ name: card.name, at: "", tokens: card.tokens }));
    head.append(costed("Cards", rows));
  }
  if (preview.injections.length) {
    /* What rides besides the story: the name of the text placed (the
       backend's, capitalised for a row) and where it rides. */
    const rows = preview.injections.map((injection) => ({
      name: capitalised(injection.label),
      at: injection.position_text,
      tokens: injection.tokens,
    }));
    head.append(costed("Injected", rows));
  }
  // the request itself, headed as the lists above it are
  head.append(element("div", "otk-section otk-context__injhead otk-context__wirehead", "Request text"));

  const wire = element("div", "otk-context__wire");
  for (const section of sections(preview.parts)) wire.append(...drawn(section));
  if (!wire.childElementCount) {
    // a request with no text yet — no premise, no message: said as an absent value
    const nothing = element("div", "otk-passage");
    nothing.append(element("p", "otk-prose otk-absent", "Empty"));
    wire.append(nothing);
  }

  body.replaceChildren(head, wire);
  footnote(popup, `~${count(shape.total_tokens)} of ${count(shape.limit)} tokens projected`);
  body.focus();
}

/* The parts between two separators, a section each: the backend decides
   what stands apart (`story.context.services.separate`), the page how it
   looks. */
function sections(parts) {
  const out = [[]];
  for (const part of parts) {
    if (part.kind === "separator") out.push([]);
    else out[out.length - 1].push(part);
  }
  return out.filter((section) => section.length);
}

/* A section as the design draws it: the summary in a grey fold labelled
   at both ends, the system message, a card, an injection or a group of
   pinned messages in a band of its own hue, messages as they are. */
function drawn(section) {
  const passages = section.map(passage);
  const kind = section[section.length - 1].provenance;
  if (_SUMMARY.has(kind)) {
    const fold = element("div", "otk-fold");
    fold.setAttribute("aria-label", "Sent as a summary, not verbatim");
    const top = span("otk-fold__label otk-fold__label--top");
    top.append(span("otk-fold__word", "summary"), span("otk-fold__arrow", "\u2193"));
    const bottom = span("otk-fold__label otk-fold__label--bottom");
    bottom.append(span("otk-fold__arrow", "\u2191"), span("otk-fold__word", "summary"));
    fold.append(top, ...passages, bottom);
    return [fold];
  }
  const band = _BANDS[kind];
  if (!band) return passages;
  const modifier = band.modifier ? ` otk-inject--${band.modifier}` : "";
  const drawnBand = element("div", `otk-inject${modifier}`);
  drawnBand.setAttribute("aria-label", band.label);
  const gutter = span("otk-inject__label");
  gutter.append(span("otk-fold__word", band.word));
  drawnBand.append(gutter, ...passages);
  return [drawnBand];
}

/* One part: its caption — the backend's, the words the terminal heads it
   with too — over its text, the reader's own lines in the voice they are
   drawn in on the page. */
function passage(part) {
  const said = part.provenance === "message" && part.role === "user";
  const drawnPassage = element("div", "otk-passage");
  drawnPassage.append(
    span("otk-passage__rubric", part.caption),
    element("p", said ? "otk-prose otk-prose--said" : "otk-prose otk-prose--wire", part.body),
  );
  return drawnPassage;
}

function costed(title, rows) {
  /* A costed list, as the design draws one under the stages: a section
     head with the total, then a row per item — its name, a dotted leader,
     where it rides, what it costs — in the request's order, as the
     backend lists them. The texts themselves are in the wire below. */
  const list = element("div", "otk-context__injected");
  const total = rows.reduce((sum, row) => sum + row.tokens, 0);
  const heading = element("div", "otk-section otk-context__injrow otk-context__injhead");
  // the total, where there is something to total: one row says its own
  const summed = rows.length > 1 ? `~${count(total)} tokens` : "";
  heading.append(span("", title), span(""), span(""), span("otk-context__injtok", summed));
  list.append(heading);
  for (const { name, at, tokens } of rows) {
    const row = element("div", "otk-context__injrow");
    row.append(
      span("otk-context__injname", name),
      span("otk-context__injdots"),
      span("otk-context__injat", at),
      span("otk-context__injtok", `~${count(tokens)} tokens`),
    );
    list.append(row);
  }
  return list;
}

function stages(shape) {
  /* What the request is MADE of, at a glance: always the same four
     stages, the empty ones drawn idle — an absent stage is a fact of
     this request, not a missing drawing. */
  const strip = element("div", "otk-context__stages");
  strip.setAttribute("aria-label", "Context window shape");
  const cell = (idle, label, figure, tok) => {
    const box = element("div", idle ? "otk-context__cell otk-context__cell--idle" : "otk-context__cell");
    box.append(
      span(idle ? "otk-label" : "otk-label otk-label--ink", label),
      span("otk-context__figure", figure),
      span("otk-context__tok", tok),
    );
    return box;
  };
  strip.append(cell(!shape.head, "Head", String(shape.head), "verbatim"));
  if (shape.history) {
    const scenes = shape.rolled_up === 1 ? "scene" : "scenes";
    strip.append(cell(false, "History recap", "1", `${shape.rolled_up} ${scenes} rolled up`));
  } else {
    strip.append(cell(true, "History recap", "—", "nothing to recap"));
  }
  if (shape.summaries) {
    strip.append(
      cell(false, "Scene summaries", String(shape.summaries), `${count(shape.middle)} messages in between`),
    );
  } else {
    strip.append(cell(true, "Scene summaries", "0", "nothing summarized"));
  }
  const tailCaption =
    shape.tail_target < shape.tail_setting
      ? `verbatim · reduced from ${shape.tail_setting} to fit`
      : "verbatim";
  strip.append(cell(!shape.tail, "Tail", String(shape.tail), tailCaption));
  return strip;
}

// ---------- the dockets: usage, balance, info ----------

export async function openUsage(scope = "") {
  openSlip("usage", "Usage");
  const story = held.story();
  const report =
    scope === "all"
      ? await api.usage.get()
      : story === null
        ? { notice: _NO_STORY, refused: true }
        : await api.usage.get({ story });
  /* A refusal is the whole answer, shown IN the slip rather than behind
     it: this report has two scopes, and the tab beside the empty one is
     the way to the other. */
  if (report.notice) {
    showDocket("usage", "Usage", [element("p", "otk-note", report.notice)]);
    scopeTabs(_SCOPES, scope);
    return;
  }
  /* Spend is grouped by what ASKED for it: a pass the extractor ran is
     not a turn the reader played, and a paid provider bills both. The
     purposes are the store's own words. */
  const blocks = [];
  let purpose = null;
  for (const row of report.rows) {
    if (row.purpose !== purpose) {
      purpose = row.purpose;
      // What a purpose is CALLED comes with the row (`reports.USAGE_PURPOSES`),
      // and the count beside it is every request under it.
      const asked = report.rows
        .filter((other) => other.purpose === purpose)
        .reduce((sum, other) => sum + other.requests, 0);
      blocks.push(section(row.purpose_label, `${count(asked)} ${asked === 1 ? "request" : "requests"}`));
    }
    blocks.push(usageGroup(row));
  }
  blocks.push(element("div", "otk-rule--double"));
  const total = element("div", "otk-total");
  total.append(span("otk-label", "total"), span("otk-total__figure", count(report.total_tokens)));
  blocks.push(total);
  // The closing sentence is the report's own — the page spells no figure
  // it was not given.
  blocks.push(element("p", "otk-note", report.note));
  showDocket("usage", "Usage", blocks, `${report.scope} · ${count(report.requests)} requests`);
  scopeTabs(_SCOPES, scope);
}

function section(name, note) {
  /* A section head outranks the names beneath it: the display face over
     a rule, not a smaller caption. */
  const head = element("div", "otk-section", name);
  head.append(span("otk-section__count", note));
  return head;
}

function usageGroup(row) {
  /* One model's spend as the slip prints it: the name, the request
     count, and a dotted leader per figure. */
  const group = element("div", "otk-v otk-v--sm");
  const head = element("div", "otk-docket__row");
  head.append(
    span("otk-docket__name", `${row.provider} · ${row.model}`),
    span("otk-label", `${count(row.requests)} ${row.requests === 1 ? "req" : "reqs"}`),
  );
  group.append(
    head,
    leader("prompt", count(row.prompt_tokens)),
    leader("cached", count(row.cached_tokens)),
    leader("reply", count(row.completion_tokens)),
    leader("rate", `${row.rate.toFixed(1)} tok/s`, "otk-accent-ink"),
  );
  return group;
}

function scopeTabs(scopes, current) {
  /* The scopes a report can be asked for, as tabs over its figures.
     Their words are the BACKEND's — the same two the report says about
     itself — so a tab and the slip under it can never disagree. */
  const strip = $("[data-scopes]", popups.get("/report"));
  if (!strip) return;
  strip.replaceChildren(
    ...(scopes ?? []).map(({ key, label }) => {
      const tab = element("button", "otk-tab", label.charAt(0).toUpperCase() + label.slice(1));
      tab.type = "button";
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-selected", String(key === current));
      tab.onclick = guard(() => openUsage(key));
      return tab;
    }),
  );
  strip.hidden = !strip.childElementCount;
}

export async function openBalance() {
  openSlip("balance", "Balance");
  /* Everything but the figures shows at once: the ROSTER costs no
     network — every row, its note, the spending sentence — and ONE
     plain read then fills the numbers and the total in place. */
  const roster = await api.balance.get({ probe: false });
  // A refusal is the whole answer, shown IN the slip the reader opened
  // — behind the modal is where a sentence goes unread.
  if (roster.notice) {
    showDocket("balance", "Balance", [element("p", "otk-note", roster.notice)]);
    return;
  }
  /* Every provider with an account to bill. A row with no figure says
     which KIND of nothing it is: no key set, an account that would not
     answer — or, on the roster, not asked yet. */
  const drawRow = (row) =>
    leader(row.label, row.money ? row.value : row.note || "…", row.money ? "" : "otk-absent");
  const rows = element("div", "otk-v otk-v--sm");
  const lines = new Map();
  for (const row of roster.rows) {
    /* Named by its CAPTION, as the terminal names it: what a provider is
       called is decided below both frontends (`reports.get_balance_report`). */
    const line = drawRow(row);
    lines.set(row.provider, line);
    rows.append(line);
  }
  /* The total's box stands from the first paint — the rule, the label,
     and a figure-sized blank — so nothing below it moves when the
     number lands. Emptied only for the rare report with no
     single-currency total to put in it. */
  // A blank with the FIGURE's own metrics — `otk-absent` swaps face
  // and would move the line 3px when the number lands.
  const totalFigure = span("otk-total__figure", "\u00a0");
  const total = element("div", "otk-total");
  total.append(span("otk-label", "on account"), totalFigure);
  const tail = element("div", "otk-v otk-v--sm");
  tail.append(element("div", "otk-rule--double"), total);
  const blocks = [element("div", "otk-hr"), rows, tail];
  // What the story on screen spends — the report's own sentence, which
  // is the half of "what have I got left" a list of accounts cannot say.
  if (roster.note) blocks.push(element("p", "otk-note", roster.note));
  showDocket("balance", "Balance", blocks);

  const report = await api.balance.get().catch(() => null);
  if (!report?.rows) return;
  for (const row of report.rows) lines.get(row.provider)?.replaceWith(drawRow(row));
  // The total is the backend's arithmetic, not the page's: it is there
  // only when one currency covers every account that answered.
  if (report.total) {
    totalFigure.textContent = report.total.text;
  } else {
    tail.replaceChildren();
  }
}

export async function openInfo() {
  openSlip("info", "Info");
  const report = await api.info.get({ story: held.story() });
  /* The report's blocks: the model's name is the subject and takes the
     title, the story on the page closes the slip, and every other fact
     is a leader. Chosen by LABEL, not by position — one this does not
     know stays a leader, so a renamed row degrades to a line. */
  const blocks = [];
  const closing = [];
  const facts = element("div", "otk-v otk-v--sm");
  let title = null;
  let measure = null;
  for (const section of report.sections) {
    if (section.note) blocks.push(element("p", "otk-note", section.note));
    for (const [label, value] of section.rows) {
      const name = label.toLowerCase();
      // the subject takes the title, the open story closes the slip, its
      // words after its messages
      if (name === "model" && !title) title = value;
      else if (name === "story") closing.push(element("span", "otk-docket__story", value));
      else if (name === "messages") measure = span("otk-index__sub", `${value} messages`);
      else if (name === "words" && measure) measure.textContent += ` · ${value} words`;
      else facts.append(leader(name, value));
    }
  }
  if (measure) closing.push(measure);
  // The rule goes under the SUBJECT — what the slip is about — not
  // between two blocks of the same kind of fact.
  if (facts.childElementCount) blocks.push(element("div", "otk-hr"), facts);
  if (closing.length) blocks.push(element("div", "otk-rule--double"));
  if (closing.length) {
    const block = element("div", "otk-v otk-v--sm");
    block.append(span("otk-label", "on the page"), ...closing);
    blocks.push(block);
  }
  showDocket("info", "Info", blocks, "", title);
  // A value the slip clips is whole in its hover hint; one that fits
  // needs none. Measured once the slip is laid out.
  for (const value of $$(".otk-docket--clip .otk-leader > :last-child", popups.get("/report"))) {
    if (value.scrollWidth > value.clientWidth) value.title = value.textContent;
  }
}

/* A value rides its leader whatever its length — clipped where it does
   not fit, as the picker's detail clips, never wrapped or set in another
   face. */
function leader(label, value, kind = "") {
  const line = element("div", "otk-leader");
  line.append(span("", label), span(kind, String(value)));
  return line;
}

/** The slip up before its data — a click must answer NOW, and the modal
    keeps further clicks from queueing screens behind it. */
function openSlip(kind, title) {
  const popup = popups.get("/report");
  if (popup.open && popup.dataset.report === kind) return;
  showDocket(kind, title, []);
}

/* The BOX each report gets, decided by kind and not by what arrived:
   balance is a column of figures on a narrow slip, usage and info take
   the default width — info clipping a value too long for it, a
   backend's url, a ladder of levels, rather than wrapping it. Every
   slip is torn to what it says — the balance included, whose whole
   shape stands from the roster with only the figures to land, so
   nothing about its height ever changes. */
const _SIZE = {
  balance: ["otk-docket--narrow"],
  usage: [],
  info: ["otk-docket--clip"],
};
// A slip that cannot change size may open before it has anything to say.
const _settles = (kind) => (_SIZE[kind] ?? []).includes("otk-docket--fixed");
const _SIZES = [...new Set(Object.values(_SIZE).flat())];

function showDocket(kind, title, blocks, note = "", subject = "") {
  const popup = popups.get("/report");
  // One slip, three reports: the kind is on the popup so a screen can
  // tell them apart; what the slip SAYS is entirely the report's.
  popup.dataset.report = kind;
  const slip = $(".otk-docket", popup);
  slip.classList.remove(..._SIZES);
  slip.classList.add(...(_SIZE[kind] ?? []));
  $("[data-title]", popup).textContent = title;
  // A report with scopes fills this in after; one without shows none,
  // and never the last report's.
  const strip = $("[data-scopes]", popup);
  if (strip) {
    strip.replaceChildren();
    strip.hidden = true;
  }
  // The subject a report is ABOUT, where a slip prints one.
  const body = $("[data-report-body]", popup);
  body.replaceChildren(...(subject ? [element("span", "otk-docket__title", subject)] : []), ...blocks);
  // Nothing to say yet means the read is still out. A slip torn to its
  // content waits out of sight rather than resizing under the pointer
  // when the answer lands; one with a settled box opens straight away.
  slip.classList.toggle("is-waiting", !blocks.length && !subject && !_settles(kind));
  // The foot carries what the report says about ITSELF — its scope, its
  // count — and nothing when it has nothing: a line naming the command
  // that opened the screen tells a reader what they just did.
  footnote(popup, note);
  if (!popup.open) popup.showModal();
  $(".otk-docket__body", popup).focus();
}
