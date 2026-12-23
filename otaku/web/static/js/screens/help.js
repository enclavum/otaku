/* The help docket: the language, the keys that go with it, and what
   the transcript answers to — and the support docket its footer opens.

   What a reader needs written down is what they cannot see on the page:
   the words a line may open or close with, the verbs that have a key
   (ctrl+y here alone, the hints under the box having no room for it),
   and the double click that opens a message — no button says so. Everything else IS on the page — a row in the contents, a
   button on its panel, a hint under the box — which is what the footer
   says.

   Every token, argument shape and group name is read from `language.js`,
   the language's one home on this side. What each row MEANS is written
   here, lowercase: a sheet has room for a caption, not for the table's
   full sentence. */

import { api } from "../api/index.js";
import { footnote, guard, popups, report, wiring } from "../kit/browser.js";
import { $, element, span } from "../kit/dom.js";
import { opens, prose, rows as syntaxRows } from "../play/language.js";

/* The keys the PAGE answers to. They belong beside the language they
   are used on, which is why they are grouped by the language's own
   halves and not listed apart. */
/* What the two halves of the language are called on the sheet. The
   medium's own headings: where a word is drawn, and under what, is the
   page's business. */
const _GROUPS = { playing: "Playing", inline: "Inside a prompt" };

const _KEYS = {
  playing: [
    [["ctrl", "u"], "discard the last turn"],
    [["ctrl", "r"], "re-run the last prompt"],
    [["ctrl", "y"], "revert the last undo or regen"],
  ],
};

/* What the transcript answers to, in a section of its own after the
   language: the page's gestures, not a word typed. */
const _TRANSCRIPT = [["double-click", "edit a message in place"]];

/* What each row of the language the sheet lists means, by its token, in
   the order it lists them: a row with no line here is not listed. */
const _MEANS = {
  "/ooc": "talk to the model out of character",
  "/draw": "draw a picture from your prompt",
  "/roll": "roll real dice (1d20+5, 3d6, 2d20kh1)",
  "/chapter": "start a new chapter at the end of the story",
  "… /ooc": "an aside out of character",
  "… /cue": "steer just the next reply — not kept in context afterwards",
};

export function openHelp() {
  const popup = popups.get("/help");
  const body = $("[data-help-body]", popup);
  const scroller = $(".otk-docket__body", popup);
  wiring(popup);

  const blocks = [];
  let group = null;
  let grid = null;
  // The story's own language and nothing else: a command is a row in the
  // contents and a button on the panel it belongs to, and a sheet that
  // repeats the menu is a sheet nobody reads.
  const order = Object.keys(_MEANS);
  const listed = syntaxRows()
    .filter((row) => order.includes(row.token))
    .sort((a, b) => order.indexOf(a.token) - order.indexOf(b.token));
  for (const row of listed) {
    const half = opens(row.token) ? "playing" : "inline";
    if (half !== group) {
      group = half;
      if (blocks.length) blocks.push(element("div", "otk-rule--double"));
      const block = element("div", "otk-v otk-v--md");
      block.append(span("otk-label", _GROUPS[half]));
      // The row that is not a word: what typing anything else does.
      if (half === "playing") {
        block.append(element("p", "otk-prose otk-prose--lead", prose()));
      }
      grid = element("div", "otk-keys-grid");
      for (const [chord, meaning] of _KEYS[half] ?? []) {
        grid.append(keys(...chord.map((key) => span("otk-key", key))), span("otk-keys__meaning", meaning));
      }
      block.append(grid);
      blocks.push(block);
    }
    const label = keys(span("otk-key", row.token));
    if (row.args) label.append(span("otk-keys__plus", row.args));
    grid.append(label, span("otk-keys__meaning", _MEANS[row.token] ?? ""));
  }

  const gestures = element("div", "otk-keys-grid");
  for (const [gesture, meaning] of _TRANSCRIPT) {
    gestures.append(keys(span("otk-key", gesture)), span("otk-keys__meaning", meaning));
  }
  const transcript = element("div", "otk-v otk-v--md");
  transcript.append(span("otk-label", "Transcript"), gestures);
  blocks.push(element("div", "otk-rule--double"), transcript);

  body.replaceChildren(...blocks);
  /* `showModal` focuses the first focusable descendant unless something
     claims it with `autofocus`. The sheet is what the reader came for,
     so the slip's body takes the focus and the keys scroll it. */
  if (!popup.open) popup.showModal();
  scroller.focus();
}

function keys(...parts) {
  /* One chord, or one typed token: the same box either way, joined by
     the same `+`. */
  const box = element("span", "otk-keys");
  parts.forEach((part, i) => {
    if (i) box.append(span("otk-keys__plus", "+"));
    box.append(part);
  });
  return box;
}

// ---------- the support docket ----------

/* The support docket, opened from the help docket's footer: a message to
   otaku's author and the address to answer at, sent through the site
   (`backend.app.integrations`) — nothing of the story attached. An empty
   field is the page's to say, the address asked for here alone (the
   terminal's line may have none) and never checked; any other refusal (a
   send that failed) is the backend's sentence. Each is said in the footer,
   the docket left open with what was typed. A request sent stays on
   screen, the confirmation in the footer and Send become Close; opened
   again, the docket starts a new one. The address is kept for it. */

export function openSupport() {
  const popup = popups.get("/support");
  const signal = wiring(popup);
  const email = $("[data-support-email]", popup);
  const message = $("[data-support-message]", popup);
  const cancel = $(".otk-close", popup);
  const send = $("[data-send]", popup);
  // a request sent last time is done; one cancelled waits as it was typed
  if (popup.dataset.sent !== undefined) {
    message.value = "";
    delete popup.dataset.sent;
  }
  send.textContent = "Send";
  cancel.style.visibility = "";
  footnote(popup, "");
  send.addEventListener(
    "click",
    // a fault is a bug, not an answer: `guard` gives the console it, the reader a sentence
    guard(async () => {
      if (popup.dataset.sent !== undefined) {
        popup.close();
        return;
      }
      if (!email.value.trim()) {
        report("Enter your email.");
        return;
      }
      if (!message.value.trim()) {
        report("Enter the message."); // the backend's sentence (`create_support_request`)
        return;
      }
      send.disabled = true;
      try {
        const answer = await api.integrations.supportRequests.create({
          body: message.value,
          email: email.value,
        });
        footnote(popup, answer.notice, answer.refused);
        if (answer.refused) return;
        popup.dataset.sent = "";
        send.textContent = "Close";
        // out of sight but not of the row: Close stands where Send stood
        cancel.style.visibility = "hidden";
      } finally {
        send.disabled = false;
      }
    }),
    { signal },
  );
  if (!popup.open) popup.showModal();
  // the body holds the focus (`autofocus`), so a phone's keyboard waits for
  // a tap; with a mouse, the caret is put in the first field at once
  if (!window.matchMedia("(pointer: coarse)").matches) email.focus();
}
