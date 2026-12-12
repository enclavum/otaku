/* The book: the story held, read as a book over the whole window — two
   pages side by side, one on a narrow window — opened by "Read as a book"
   in the contents and put down by Esc or close. Turned by the arrow keys,
   Page Up and Down, Space, the wheel, a click on either page, or a page
   dragged across the spine (a swipe on touch); the rail at the foot jumps
   anywhere, its ticks the chapters.

   Read once as it opens, from the story's messages along its chain: its
   chapters, the replies' prose, the reader's turns (left out at a press,
   the book flowing again), and the picture each message shows, with its
   caption — a /draw line's, its words. Tool calls, questions and notes, and the lines with the model
   out of character and their replies, are not the story and are left
   out. A row the story layouts run on into the one before it runs on
   into that paragraph here too (`join_type`), and a line written in them
   is the story's prose, not a turn.

   Pages are laid out at one logical size and the book scaled to fit, so a
   page holds the same words at any window size; past a scale of 1.25 the
   type stops growing and the page holds more instead. A paragraph that
   runs over a page is cut at the last word that fits and carries on
   overleaf. The reader's two settings — the turns in or out, dark or
   light — are kept in this browser (`_KEPT`); until dark or light is
   set, the book is in the app's. Esc and close put it down as every
   window (`app.js`). */

import { api } from "../api/index.js";
import { $, $$, element, span } from "../kit/dom.js";
import { typeset } from "../kit/prose.js";
import { isGuide } from "../play/guide.js";
import * as held from "../play/held.js";
import { isToken } from "../play/language.js";

// A page's logical shape (width by height), what it is laid out at.
const _PAGE_W = 460;
const _PAGE_H = 680;
// The largest a page is drawn; past it the page grows and holds more.
const _MAX_SCALE = 1.25;
// Below this window width — or a window taller than wide — one page.
const _NARROW = 760;
// How long a page takes to turn, in milliseconds.
const _TURN_MS = 720;
// Where this browser keeps the reader's settings: `{ theme, turns }`.
const _KEPT = "otaku-book";

let wired = null;

/** Open the story held as a book. Nothing happens while none is held. */
export async function openBook() {
  const story = held.story();
  if (story === null) return;
  const dialog = $('dialog[data-dialog="book"]');
  const [facts, messages] = await Promise.all([api.stories.get(story), api.stories.messages.list(story)]);
  if (facts.refused) return;
  const title = facts.title || facts.label;
  $("[data-book-title]", dialog).textContent = title;
  wired?.abort();
  wired = new AbortController();
  dialog.addEventListener("close", () => wired?.abort(), { once: true });
  showTheme(dialog, readKept().theme ?? "");
  dialog.showModal();
  $("[data-book-stage]", dialog).focus();
  await document.fonts?.ready;
  if (!dialog.open) return;
  leaf(dialog, title, storyBlocks(messages), wired.signal);
}

// ---------- what the book holds ----------

/** The story's messages as the book's blocks, in order: a chapter
    (`ch`), a paragraph of the story (`p`), a turn of the reader's
    (`you`), a picture (`fig`). */
function storyBlocks(messages) {
  const blocks = [];
  let runOn = null; // the paragraph an inline row runs on into
  for (const message of messages) {
    if (message.role === "tool" || message.kind === "ooc") continue;
    if (message.kind === "chapter") {
      const text = (kind) => message.segments?.find((segment) => segment.kind === kind)?.text;
      const heading = text("chapter_title");
      if (heading !== undefined) blocks.push({ kind: "ch", number: text("chapter_number") ?? "", text: heading });
      runOn = null;
      continue;
    }
    // a line written in the story layouts is the story's prose
    const isTurn = message.role === "user" && message.mode !== "story";
    const words = message.kind === "draw" ? "" : proseOf(message);
    words
      .split(/\n\s*\n/)
      .map((paragraph) => paragraph.trim())
      // the guide is the page's, never the story's (`play/guide.js`)
      .filter((paragraph) => paragraph && !isGuide(paragraph))
      .forEach((text, i) => {
        if (i === 0 && !isTurn && message.join_type === "inline" && runOn) {
          runOn.text = `${runOn.text} ${text}`;
          return;
        }
        const block = { kind: isTurn ? "you" : "p", text };
        blocks.push(block);
        runOn = isTurn ? null : block;
      });
    const shown = message.illustrations?.find((illustration) => illustration.selected);
    if (shown) {
      blocks.push({
        kind: "fig",
        src: api.pictures.url(shown.picture.file),
        // a /draw line's picture is captioned by the line's own words, the
        // prompt as typed: the story's addition and the negative prompt are
        // the drawing's, never the line's
        text: message.kind === "draw" ? proseOf(message) : shown.caption,
        shape: shown.aspect,
      });
      runOn = null;
    }
  }
  return blocks;
}

function proseOf(message) {
  /* A reply's prose, its tool calls left out; a played line's story
     words, its asides with the model and its command words left out. */
  const prose = (message.segments ?? []).filter((segment) => segment.kind === "prose").map((segment) => segment.text);
  if (message.role !== "user") return prose.map((text) => text.trim()).join("\n\n");
  return prose
    .join(" ")
    .split(/\s+/)
    .filter((word) => word && !isToken(word))
    .join(" ");
}

function blockNode(block) {
  if (block.kind === "ch") {
    const box = element("div", "otk-book-ch");
    box.append(element("div", "otk-book-ch__num", block.number));
    box.append(element("h2", "otk-book-ch__title", block.text));
    return box;
  }
  if (block.kind === "fig") {
    const figure = element("figure", "otk-book-fig");
    figure.dataset.shape = block.shape;
    const image = element("img");
    image.alt = "";
    image.src = block.src;
    figure.append(image);
    if (block.text) figure.append(element("figcaption", "", block.text));
    return figure;
  }
  const paragraph = element("p", block.kind === "you" ? "otk-book-you" : "");
  if (block.kind === "you") paragraph.append(block.text);
  else paragraph.append(...typeset(block.text).nodes);
  return paragraph;
}

// ---------- the book ----------

function leaf(dialog, title, blocks, signal) {
  /* The pages laid out and shown, and every way of turning them wired
     until `signal` aborts — the book put down, or opened again. */
  const stage = $("[data-book-stage]", dialog);
  const book = $("[data-book-book]", dialog);
  const turning = $("[data-book-leaf]", dialog);
  const slotL = $('[data-slot="l"]', dialog);
  const slotR = $('[data-slot="r"]', dialog);
  const measure = $("[data-book-measure]", dialog);
  const turnsButton = $("[data-book-turns]", dialog);
  let pageH = 0;
  let pages = [];
  let mode = "spread";
  let pos = 0;
  let busy = false;
  let showTurns = readKept().turns ?? true;
  turnsButton.setAttribute("aria-pressed", String(showTurns));
  dialog.dataset.mode = mode;
  turning.hidden = true; // a turn the book was put down in is over

  // ---- pagination: one measured page filled at a time
  const skeleton = (page) => {
    page.replaceChildren(element("div", "otk-book-head"), element("div", "otk-book-body"), element("div", "otk-book-folio"));
    return $(".otk-book-body", page);
  };
  const fits = (body) => body.scrollHeight <= body.clientHeight + 0.5;
  const wordsOf = (node) => {
    const out = [];
    const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
    let text;
    while ((text = walker.nextNode())) {
      for (const match of text.textContent.matchAll(/\S+/g)) out.push([text, match.index + match[0].length, match.index]);
    }
    return out;
  };
  // the paragraph to its `k`th word (`isHead`), or from it on
  const cut = (node, k, isHead) => {
    const copy = node.cloneNode(true);
    const words = wordsOf(copy);
    const range = document.createRange();
    if (isHead) {
      const [text, end] = words[k - 1];
      range.setStart(text, end);
      range.setEnd(copy, copy.childNodes.length);
    } else {
      const [text, , start] = words[k];
      range.setStart(copy, 0);
      range.setEnd(text, start);
    }
    range.deleteContents();
    return copy;
  };
  const paginate = () => {
    const out = [];
    let body = skeleton(measure);
    let chapter = "";
    let opens = false;
    const flush = () => {
      if (body.childNodes.length) out.push({ kind: "text", html: body.innerHTML, chapter, opens });
      body = skeleton(measure);
      opens = false;
    };
    for (const block of blocks) {
      if (block.kind === "you" && !showTurns) continue;
      if (block.kind === "ch") {
        flush();
        chapter = block.text;
        opens = true;
        body.append(blockNode(block));
        continue;
      }
      let node = blockNode(block);
      for (;;) {
        body.append(node);
        if (fits(body)) break;
        node.remove();
        if (block.kind === "fig") {
          flush();
          body.append(node);
          break;
        }
        // the most words of it that fit, found by halving
        const total = wordsOf(node).length;
        let lo = 0;
        let hi = total - 1;
        while (lo < hi) {
          const mid = (lo + hi + 1) >> 1;
          const head = cut(node, mid, true);
          body.append(head);
          const isFitting = fits(body);
          head.remove();
          if (isFitting) lo = mid;
          else hi = mid - 1;
        }
        // too few to leave behind: the whole of it overleaf
        if (lo < 4) {
          if (!body.childNodes.length) {
            body.append(node);
            break;
          }
          flush();
          continue;
        }
        body.append(cut(node, lo, true));
        flush();
        node = cut(node, lo, false);
        node.classList.add("otk-book-cont");
      }
    }
    flush();
    pages = [{ kind: "title" }, ...out, { kind: "fin" }];
  };

  // ---- one page into a page element; past either end an endpaper
  const fill = (page, i, side) => {
    const shown = pages[i];
    page.className = [...page.classList].filter((name) => /^otk-book-(page|leaf__)/.test(name)).join(" ");
    const marks = [span("otk-book-edge"), span("otk-book-shade"), span("otk-book-under")];
    if (!shown) {
      page.classList.add("is-end");
      page.replaceChildren(...marks.slice(1));
      return;
    }
    if (shown.kind === "title") {
      const box = element("div", "otk-book-title");
      box.append(
        element("div", "otk-book-title__name", title),
        element("div", "otk-book-title__rule"),
        element("div", "otk-book-title__imprint", "otaku"),
      );
      page.replaceChildren(box, ...marks);
      return;
    }
    if (shown.kind === "fin") {
      const box = element("div", "otk-book-fin");
      box.append(element("div", "otk-book-fin__mark"), element("div", "otk-book-fin__text", "the story so far"));
      page.replaceChildren(box, ...marks);
      return;
    }
    // the running head: the story's title on the left, the chapter on the right, none where one opens
    const head = shown.opens ? "" : side === "l" ? title : shown.chapter;
    const body = element("div", "otk-book-body");
    body.innerHTML = shown.html;
    page.replaceChildren(element("div", "otk-book-head", head), body, element("div", "otk-book-folio", String(i)), ...marks);
  };

  // ---- where it stands: a spread s shows pages 2s-1 and 2s, one page page i
  const last = () => (mode === "spread" ? Math.floor(pages.length / 2) : pages.length - 1);
  const spreadOf = (i) => (i <= 0 ? 0 : Math.ceil(i / 2));
  const show = () => {
    if (mode === "spread") {
      fill(slotL, 2 * pos - 1, "l");
      fill(slotR, 2 * pos, "r");
    } else fill(slotR, pos, "r");
    // the fore-edges trade thickness as it is read
    const read = last() ? pos / last() : 0;
    book.style.setProperty("--lt", `${(1 + 6 * read).toFixed(1)}px`);
    book.style.setProperty("--rt", `${(1 + 6 * (1 - read)).toFixed(1)}px`);
    showRail();
  };

  // ---- the turn: the leaf carries the page turned, front and back, over the page it uncovers; p runs 0 to 1
  let turn = null;
  const setUp = (dir) => {
    turning.dataset.dir = dir;
    turning.hidden = false;
    const front = $('[data-face="front"]', turning);
    const back = $('[data-face="back"]', turning);
    if (mode === "spread") {
      if (dir === "next") {
        fill(slotR, 2 * (pos + 1), "r");
        fill(front, 2 * pos, "r");
        fill(back, 2 * pos + 1, "l");
        turn = { under: slotR };
      } else {
        fill(slotL, 2 * (pos - 1) - 1, "l");
        fill(front, 2 * pos - 1, "l");
        fill(back, 2 * pos - 2, "r");
        turn = { under: slotL };
      }
    } else {
      if (dir === "next") {
        fill(slotR, pos + 1, "r");
        fill(front, pos, "r");
        fill(back, pos, "r");
      } else {
        fill(slotR, pos, "r");
        fill(front, pos - 1, "r");
        fill(back, pos - 1, "r");
      }
      back.classList.add("is-blank");
      turn = { under: slotR };
    }
    turn.dir = dir;
    setP(0);
  };
  const setP = (p) => {
    turn.p = p;
    const isSingleBack = mode === "single" && turn.dir === "prev";
    let angle;
    if (mode === "spread") angle = turn.dir === "next" ? -180 * p : 180 * p;
    else angle = turn.dir === "next" ? -180 * p : -180 * (1 - p);
    turning.style.transform = `rotateY(${angle}deg)`;
    const lift = Math.sin(Math.PI * Math.min(1, Math.max(0, isSingleBack ? 1 - p : p)));
    turning.style.setProperty("--fs", (0.55 * lift).toFixed(3));
    turning.style.setProperty("--bs", (0.45 * lift).toFixed(3));
    const shadow = isSingleBack ? p * 0.9 : (1 - p) * 0.9 * Math.min(1, p * 6);
    turn.under.style.setProperty("--us", shadow.toFixed(3));
  };
  const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  const tween = (to, ms, done) => {
    const from = turn.p;
    const begun = performance.now();
    const step = (now) => {
      const k = Math.min(1, (now - begun) / ms);
      setP(from + (to - from) * ease(k));
      if (k < 1) requestAnimationFrame(step);
      else done();
    };
    requestAnimationFrame(step);
  };
  const end = (isTurned) => {
    if (isTurned) pos += turn.dir === "next" ? 1 : -1;
    turning.hidden = true;
    turn.under.style.setProperty("--us", 0);
    turn = null;
    busy = false;
    show();
  };
  const can = (dir) => (dir === "next" ? pos < last() : pos > 0);
  const turnTo = (dir) => {
    if (busy || !can(dir)) return;
    busy = true;
    setUp(dir);
    tween(1, _TURN_MS, () => end(true));
  };
  const jump = (to) => {
    if (busy) return;
    pos = Math.max(0, Math.min(last(), to));
    show();
  };
  // laid out again — the turns in or out, the page another size — on the same place in the story
  const keepPlace = () => {
    const read = last() ? pos / last() : 0;
    paginate();
    pos = Math.round(read * last());
    ticks();
    show();
  };

  // ---- the book fitted to the window, a narrow one getting one page;
  // whether the page changed its size, and the words must flow again
  const fit = () => {
    const width = stage.clientWidth;
    const height = stage.clientHeight - 44;
    const isNarrow = innerWidth < _NARROW || width / height < 0.95;
    const next = isNarrow ? "single" : "spread";
    if (next !== mode) {
      const page = mode === "spread" ? Math.max(0, 2 * pos - 1 + (pos === 0 ? 1 : 0)) : pos;
      mode = next;
      dialog.dataset.mode = next;
      pos = next === "spread" ? spreadOf(page) : page;
    }
    const pad = isNarrow ? 16 : 40;
    const columns = mode === "spread" ? 2 : 1;
    const shownH = Math.min(height - 56, (((width - pad * 2) / columns) * _PAGE_H) / _PAGE_W);
    const scale = Math.min(_MAX_SCALE, shownH / _PAGE_H);
    const h = Math.round(shownH / scale / 8) * 8;
    stage.style.setProperty("--s", scale.toFixed(4));
    dialog.style.setProperty("--ph", `${h}px`);
    dialog.style.setProperty("--pw", `${Math.round((h * _PAGE_W) / _PAGE_H)}px`);
    const isResized = h !== pageH;
    pageH = h;
    return isResized;
  };

  // ---- the rail: a tick at each chapter, a bar as wide as what shows
  const rail = $("[data-book-rail]", dialog);
  const thumb = $("[data-book-thumb]", dialog);
  const ticks = () => {
    for (const tick of $$(".otk-book-rail__tick", rail)) tick.remove();
    pages.forEach((page, i) => {
      if (!page.opens) return;
      const tick = span("otk-book-rail__tick");
      const at = mode === "spread" ? spreadOf(i) : i;
      tick.style.left = `${(100 * at) / Math.max(1, last())}%`;
      rail.append(tick);
    });
  };
  const showRail = () => {
    const n = last();
    const width = Math.max(100 / (n + 1), 1.5);
    thumb.style.width = `${width}%`;
    thumb.style.left = `calc(${n ? pos / n : 0} * (100% - ${width}%))`;
    rail.setAttribute("aria-valuemin", "0");
    rail.setAttribute("aria-valuemax", String(n));
    rail.setAttribute("aria-valuenow", String(pos));
    const texts = pages.length - 2;
    const ids = mode === "spread" ? [2 * pos - 1, 2 * pos] : [pos];
    const shown = ids.filter((i) => pages[i]?.kind === "text");
    const where = shown.length > 1 ? `pp. ${shown[0]}–${shown[1]}` : `p. ${shown[0]}`;
    $("[data-book-count]", dialog).textContent = shown.length ? `${where} of ${texts}` : pos === 0 ? "title" : "end";
    $("[data-book-where]", dialog).textContent = shown.length ? pages[shown.at(-1)].chapter : "";
  };
  const railTo = (x) => {
    const box = rail.getBoundingClientRect();
    jump(Math.round(Math.max(0, Math.min(1, (x - box.left) / box.width)) * last()));
  };
  rail.addEventListener(
    "pointerdown",
    (event) => {
      rail.setPointerCapture(event.pointerId);
      railTo(event.clientX);
      const move = (moved) => railTo(moved.clientX);
      rail.addEventListener("pointermove", move);
      rail.addEventListener("pointerup", () => rail.removeEventListener("pointermove", move), { once: true });
    },
    { signal },
  );
  rail.addEventListener(
    "keydown",
    (event) => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      event.stopPropagation();
      jump(pos + (event.key === "ArrowRight" ? 1 : -1));
    },
    { signal },
  );

  // ---- turning: a page dragged or swiped, a page clicked, the keys, the wheel
  let drag = null;
  const sideOf = (x) => {
    const box = book.getBoundingClientRect();
    if (mode === "spread") return x < box.left + box.width / 2 ? "prev" : "next";
    return x < box.left + box.width / 3 ? "prev" : "next";
  };
  stage.addEventListener(
    "pointerdown",
    (event) => {
      if (busy || event.button) return;
      drag = { x: event.clientX, at: performance.now(), dir: null, id: event.pointerId };
    },
    { signal },
  );
  stage.addEventListener(
    "pointermove",
    (event) => {
      if (!drag) {
        // a page under the pointer shades its outer edge, as one about to turn
        const side = sideOf(event.clientX);
        const box = book.getBoundingClientRect();
        const isOn = event.clientY > box.top && event.clientY < box.bottom && event.clientX > box.left - 20 && event.clientX < box.right + 20;
        if (isOn && can(side)) book.dataset.hover = side;
        else delete book.dataset.hover;
        return;
      }
      const dx = event.clientX - drag.x;
      if (!drag.dir) {
        if (Math.abs(dx) < 8) return;
        const dir = dx < 0 ? "next" : "prev";
        if (!can(dir)) {
          drag = null;
          return;
        }
        drag.dir = dir;
        busy = true;
        stage.setPointerCapture(drag.id);
        delete book.dataset.hover;
        setUp(dir);
      }
      const across = book.getBoundingClientRect().width * (mode === "spread" ? 0.8 : 1.1);
      const along = drag.dir === "next" ? -dx : dx;
      setP(Math.max(0, Math.min(1, along / across)));
      drag.speed = along / Math.max(1, performance.now() - drag.at);
    },
    { signal },
  );
  const release = (event) => {
    if (!drag) return;
    const ended = drag;
    drag = null;
    if (!ended.dir) {
      if (Math.abs(event.clientX - ended.x) < 8) turnTo(sideOf(event.clientX));
      return;
    }
    const isTurned = turn.p > 0.35 || (ended.speed || 0) > 0.6;
    tween(isTurned ? 1 : 0, Math.max(160, 600 * (isTurned ? 1 - turn.p : turn.p)), () => end(isTurned));
  };
  stage.addEventListener("pointerup", release, { signal });
  stage.addEventListener("pointercancel", release, { signal });
  stage.addEventListener(
    "pointerleave",
    () => {
      if (!drag) delete book.dataset.hover;
    },
    { signal },
  );
  let swept = 0;
  let quietUntil = 0;
  stage.addEventListener(
    "wheel",
    (event) => {
      event.preventDefault();
      if (busy || performance.now() < quietUntil) {
        swept = 0;
        return;
      }
      swept += Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY;
      if (Math.abs(swept) > 60) {
        turnTo(swept > 0 ? "next" : "prev");
        swept = 0;
        quietUntil = performance.now() + 900;
      }
    },
    { passive: false, signal },
  );
  dialog.addEventListener(
    "keydown",
    (event) => {
      const key = event.key;
      // a button's own Space presses it
      if (key === " " && event.target.closest?.("button")) return;
      if (key === "ArrowRight" || key === "PageDown" || (key === " " && !event.shiftKey)) turnTo("next");
      else if (key === "ArrowLeft" || key === "PageUp" || (key === " " && event.shiftKey)) turnTo("prev");
      else if (key === "Home") jump(0);
      else if (key === "End") jump(last());
      else return;
      event.preventDefault();
    },
    { signal },
  );

  // ---- the reader's settings: the turns in or out, dark or light
  turnsButton.addEventListener(
    "click",
    () => {
      showTurns = !showTurns;
      turnsButton.setAttribute("aria-pressed", String(showTurns));
      keep({ turns: showTurns });
      keepPlace();
    },
    { signal },
  );
  $("[data-book-theme]", dialog).addEventListener(
    "click",
    () => {
      const theme = shownTheme(dialog) === "dark" ? "light" : "dark";
      keep({ theme });
      showTheme(dialog, theme);
    },
    { signal },
  );
  addEventListener(
    "resize",
    () => {
      if (fit()) keepPlace();
      else {
        ticks();
        show();
      }
    },
    { signal },
  );

  pos = 0;
  fit();
  paginate();
  ticks();
  show();
}

// ---------- the reader's settings ----------

/** What this browser keeps of the reader's settings; nothing where it
    keeps nothing. */
function readKept() {
  try {
    const kept = JSON.parse(localStorage.getItem(_KEPT) ?? "{}");
    return kept && typeof kept === "object" ? kept : {};
  } catch {
    return {};
  }
}

function keep(settings) {
  try {
    localStorage.setItem(_KEPT, JSON.stringify({ ...readKept(), ...settings }));
  } catch {
    // a browser that keeps nothing has them for this reading alone
  }
}

function showTheme(dialog, theme) {
  /* The book in `theme` — "" the app's — and its button naming the
     other one. */
  if (theme) dialog.dataset.theme = theme;
  else delete dialog.dataset.theme;
  $("[data-book-theme]", dialog).textContent = shownTheme(dialog) === "dark" ? "light" : "dark";
}

function shownTheme(dialog) {
  // the book's own, else the app's as the page draws it
  return dialog.dataset.theme || (getComputedStyle(dialog).colorScheme.includes("dark") ? "dark" : "light");
}
