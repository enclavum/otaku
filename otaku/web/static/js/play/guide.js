/* The guide a reply carries as a marker — a paragraph that is `[[guide]]`
   and nothing else — told in the page's own words: where its models, its
   stories, its characters, the premise and the help are, each a link
   that opens its window (`data-command`, the page's click handler; a
   Models tab by `data-place`). The terminal swaps the same marker for its
   own (`otaku/terminal/tty/guide.py`): what each says is its medium's,
   the backend passing the marker on as typed. */

import { element } from "../kit/dom.js";

// A paragraph that is the marker alone, kept in a split's pieces.
const _MARKER = /^(\[\[guide\]\])$/m;
const _MARKER_TEXT = "[[guide]]";

/* The guide, a paragraph a row: its runs, each text or a link — its
   words, the command it runs and the Models tab it opens on. */
const _GUIDE = [
  [
    "First, set up your local backends or cloud API keys in the ",
    ["Models window", "/model", "providers"],
    ", then choose your ",
    ["writing model", "/model", "writing"],
    " and, optionally, an ",
    ["illustrator model", "/model", "illustrator"],
    ".",
  ],
  [
    "After that, you can start a new story from scratch in the ",
    ["Stories window", "/stories"],
    ", or, if you prefer playing with character cards, import them in the ",
    ["Characters window", "/characters"],
    " and start a story with them. You can add your world info in the ",
    ["story premise", "/system"],
    ". Don't forget to check ",
    ["Help", "/help"],
    " for the commands you can use while playing.",
  ],
];

/** Whether a paragraph is the guide's marker: the book, which reads the
    story alone, leaves it out. */
export function isGuide(paragraph) {
  return paragraph.trim() === _MARKER_TEXT;
}

/** `text`'s paragraphs, each typeset by `typeset`, the guide's links in
    place of its marker's: what the transcript draws a reply's prose as. */
export function withGuide(text, typeset) {
  return text.split(_MARKER).flatMap((piece) => (piece === _MARKER_TEXT ? guideNodes() : typeset(piece)));
}

function guideNodes() {
  /* The guide as a reply's prose is drawn — its paragraphs one blank
     line apart in the reply's pre-wrap block — each link opening its
     window. */
  return _GUIDE.flatMap((runs, i) => [
    ...(i ? [document.createTextNode("\n\n")] : []),
    ...runs.map((run) => {
      if (typeof run === "string") return document.createTextNode(run);
      const [words, command, place] = run;
      const link = element("a", "otk-guide__link", words);
      link.href = "#";
      link.dataset.command = command;
      if (place) link.dataset.place = place;
      return link;
    }),
  ]);
}
