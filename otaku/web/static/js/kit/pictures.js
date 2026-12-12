/* A turn's pictures, wherever the page shows a turn: the tiles under it,
   and the picture at full size that a tile opens. The transcript and the
   dossier's reader draw the same tiles from the same row facts, so the
   drawing lives once, below both. Nothing here knows which screen asked. */

import { api } from "../api/index.js";
import { $, $$, element, span } from "./dom.js";

export function thumbs(attachments) {
  /* One tile per picture, the thumbnail the store cut for it; a tile is
     a way in to the picture at full size. The alt text is the measure —
     no name is stored, and the reader of a screen reader gets what the
     row knows. */
  const strip = element("div", "otk-thumbs");
  attachments.forEach((picture, at) => {
    const tile = element("button", "otk-thumb");
    tile.type = "button";
    tile.setAttribute("aria-label", `picture, ${picture.width} × ${picture.height}, open`);
    const image = element("img");
    image.alt = "";
    image.loading = "lazy";
    image.src = api.pictures.thumbnail.url(picture.file);
    tile.append(image);
    tile.onclick = () => openPicture(attachments, at);
    strip.append(tile);
  });
  return strip;
}

/** Pips under a picture, one for each of `count`, the one shown (`at`)
    lit — five at most, sliding with it, an end one shrunk (`data-edge`)
    where more lie beyond it that way — named for a screen reader as the
    `noun` shown of how many. */
export function drawPips(box, at, count, noun = "Picture") {
  const shown = Math.min(5, count);
  const start = count > 5 ? Math.max(0, Math.min(at - 2, count - 5)) : 0;
  box.setAttribute("aria-label", `${noun} ${at + 1} of ${count}`);
  box.replaceChildren(
    ...Array.from({ length: shown }, (_, k) => {
      const pip = element("i");
      if (start + k === at) pip.dataset.now = "";
      if ((k === 0 && start > 0) || (k === shown - 1 && start + shown < count)) pip.dataset.edge = "";
      return pip;
    }),
  );
}

export function openPicture(attachments, at, { onShow = null, titles = null, ratio = null } = {}) {
  /* The file as the model saw it, on the desk: esc closes it as any
     dialog, Close and a click on the desk do the same. The measure
     under it is the row's — width by height, and the bytes stored. A
     turn with several pictures is walked from here, by the arrows on
     the picture's sides or the arrow keys, clamped at the ends — in a
     window as wide as the widest of them and as tall as the tallest
     needs, so a flip never changes its size. From a plate (`titles`,
     each picture's caption): the caption in the foot after the measure,
     and `onShow` told the place of each picture stepped to, the
     one shown selected (`plates.js`). Given a `ratio` — `[width,
     height]`, a plate's — the frame is cut to it and every picture fills
     it, enlarged where it is smaller and a sliver of one of another ratio
     trimmed, as the plate shows them: no band beside any. */
  const dialog = $('dialog[data-dialog="picture"]');
  const frame = $(".otk-lightbox__frame", dialog);
  const image = $("img", frame);
  const prev = $("[data-prev]", dialog);
  const next = $("[data-next]", dialog);
  const several = attachments.length > 1;
  const show = (index) => {
    at = index;
    const picture = attachments[at];
    // The row knows the picture's measure, so the frame takes its size
    // before a byte arrives — on a slow machine the dialog would otherwise
    // open as tall as its arrows and grow when the picture lands.
    image.width = picture.width;
    image.height = picture.height;
    image.src = api.pictures.url(picture.file);
    for (const link of $$(".otk-lightbox__open", dialog)) link.href = api.pictures.url(picture.file);
    showMeasure($(".otk-lightbox__meta", dialog), picture);
    $(".otk-lightbox__title", dialog).textContent = titles?.[at] ?? "";
    // one picture alone has no count, and its measure takes the count's place
    const count = $(".otk-lightbox__count", dialog);
    count.textContent = several ? `${at + 1} of ${attachments.length}` : "";
    count.hidden = !several;
    prev.hidden = next.hidden = !several;
    prev.setAttribute("aria-disabled", String(at === 0));
    next.setAttribute("aria-disabled", String(at === attachments.length - 1));
  };
  const step = (by) => {
    const to = at + by;
    if (to < 0 || to >= attachments.length) return;
    show(to);
    onShow?.(to);
  };
  const wired = new AbortController();
  const down = () => {
    wired.abort();
    if (dialog.open) dialog.close();
    image.removeAttribute("src");
  };
  $("[data-close]", dialog).addEventListener("click", down, { signal: wired.signal });
  prev.addEventListener("click", () => step(-1), { signal: wired.signal });
  next.addEventListener("click", () => step(1), { signal: wired.signal });
  dialog.addEventListener(
    "keydown",
    (event) => {
      if (event.key === "ArrowLeft") step(-1);
      else if (event.key === "ArrowRight") step(1);
      else return;
      event.preventDefault();
    },
    { signal: wired.signal },
  );
  dialog.addEventListener("click", (event) => event.target === dialog && down(), { signal: wired.signal });
  dialog.addEventListener("close", down, { signal: wired.signal });
  dialog.toggleAttribute("data-plate", titles !== null);
  dialog.toggleAttribute("data-filled", ratio !== null);
  show(at);
  dialog.showModal();
  if (ratio) fitRatio(ratio, frame, image);
  else fit(attachments, dialog, frame, image);
}

function fitRatio([across, up], frame, image) {
  /* `frame` cut to `across` by `up`: as wide as it may be, and as tall as
     that makes it — narrower where the window, which holds `image`
     (`.otk-lightbox img`), would not take that height. Measured with the
     dialog open. */
  frame.style.width = frame.style.minHeight = frame.style.height = "";
  const room = frame.clientWidth;
  const held = parseFloat(getComputedStyle(image).maxHeight) || Infinity;
  const width = Math.floor(Math.min(room, (held * across) / up));
  frame.style.width = `${width}px`;
  frame.style.height = `${Math.floor((width * up) / across)}px`;
}

function fit(attachments, dialog, frame, image) {
  /* `frame` as wide as the widest of `attachments` and as tall as the
     tallest, each shown at its own size, never enlarged, and held as the
     stylesheet holds `image`, the one shown: to the frame's widest (its
     `max-width`) and to the window (`max-height`, `.otk-lightbox img`).
     Never narrower than the foot needs for the longest measure among
     them, which would leave the dialog wider than its frame. Measured
     with the dialog open. */
  frame.style.width = frame.style.minHeight = frame.style.height = "";
  const room = frame.clientWidth;
  const held = parseFloat(getComputedStyle(image).maxHeight) || Infinity;
  const shown = attachments.map((each) => Math.min(1, room / each.width, held / each.height));
  const foot = $(".otk-lightbox__foot", dialog);
  const meta = $(".otk-lightbox__meta", dialog);
  const said = [...meta.childNodes];
  foot.style.width = "max-content";
  let least = 0;
  for (const each of attachments) {
    showMeasure(meta, each);
    least = Math.max(least, foot.offsetWidth);
  }
  meta.replaceChildren(...said);
  foot.style.width = "";
  const widest = Math.max(...attachments.map((each, at) => each.width * shown[at]));
  frame.style.width = `${Math.ceil(Math.min(room, Math.max(least, widest)))}px`;
  frame.style.minHeight = `${Math.ceil(Math.max(...attachments.map((each, at) => each.height * shown[at])))}px`;
}

function showMeasure(meta, picture) {
  /* The foot's measure of a picture: width by height, and the bytes
     stored — a span of their own, which a phone's foot leaves out. */
  meta.replaceChildren(
    `${picture.width} × ${picture.height}`,
    span("otk-lightbox__bytes", ` · ${sized(picture.size)}`),
  );
}

function sized(bytes) {
  // Decimal, as a phone and the intake's own limit count it.
  return bytes >= 1_000_000 ? `${(bytes / 1_000_000).toFixed(1)} MB` : `${Math.round(bytes / 1000)} KB`;
}
