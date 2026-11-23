/* Where a picture's main face stands — found here, on the page, the one
   frontend that shows pictures. A face detector made for drawn faces that
   finds photographed ones too (DeepGHS's anime face detection, a YOLOv8n,
   MIT), run by onnxruntime-web (MIT): both vendored under /vendor, the
   runtime and the model loaded on the first call and kept for the page's
   life, so a page that never asks loads neither. */

// The vendored runtime's folder, and the model.
const RUNTIME = "/vendor/onnxruntime-web-1.31.1/";
const MODEL = "/vendor/anime-face-detection-v1.4-n/model.onnx";
// The square the model reads, a picture fitted into it from its top left,
// the rest of it grey.
const SIZE = 640;
const PADDING = "rgb(114, 114, 114)";
// The least a face scores (the model's own threshold), and how much two
// boxes overlap before they are one face.
const THRESHOLD = 0.278;
const OVERLAP = 0.5;
// A face's box grown to take in hair and chin, and lifted by this share
// of its height so the hair above it is in it.
const MARGIN = 1.6;
const LIFT = 0.1;

let loading = null;  // the runtime and the model, once asked for

export async function findFace(picture) {
  /* `picture` — anything a canvas draws: an <img> loaded, an ImageBitmap —
     as its main face: a square { left, top, side } in its own pixels,
     kept inside it. The main face is the largest nearest the middle; null
     where the picture has none. */
  const { ort, session } = await model();
  const width = picture.naturalWidth || picture.width;
  const height = picture.naturalHeight || picture.height;
  const scale = SIZE / Math.max(width, height);
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = SIZE;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  context.fillStyle = PADDING;
  context.fillRect(0, 0, SIZE, SIZE);
  context.drawImage(picture, 0, 0, Math.round(width * scale), Math.round(height * scale));
  const { data } = context.getImageData(0, 0, SIZE, SIZE);
  // RGB planes of 0 to 1, one after another, as the model reads them
  const area = SIZE * SIZE;
  const planes = new Float32Array(3 * area);
  for (let at = 0; at < area; at++) {
    planes[at] = data[4 * at] / 255;
    planes[area + at] = data[4 * at + 1] / 255;
    planes[2 * area + at] = data[4 * at + 2] / 255;
  }
  const input = new ort.Tensor("float32", planes, [1, 3, SIZE, SIZE]);
  const [output] = Object.values(await session.run({ [session.inputNames[0]]: input }));
  const faces = merged(candidates(output, scale));
  const main = mainFace(faces, width, height);
  return main && square(main, width, height);
}

function model() {
  /* The runtime and the model, loaded once; a load that failed is tried
     again at the next call. One thread: more need the page to be
     cross-origin isolated, which it is not. */
  loading ??= (async () => {
    const ort = await import(`${RUNTIME}ort.wasm.min.mjs`);
    ort.env.wasm.wasmPaths = RUNTIME;
    ort.env.wasm.numThreads = 1;
    const session = await ort.InferenceSession.create(MODEL, { executionProviders: ["wasm"] });
    return { ort, session };
  })().catch((error) => {
    loading = null;
    throw error;
  });
  return loading;
}

function candidates(output, scale) {
  /* Every box the model scored above THRESHOLD, in the picture's pixels:
     its output is each candidate's centre, size and score, as rows of
     candidates or as rows of fields — read either way. */
  const [, rows, columns] = output.dims;
  const values = output.data;
  const isByCandidate = rows > columns;
  const count = isByCandidate ? rows : columns;
  const fields = isByCandidate ? columns : rows;
  const read = (field, at) => (isByCandidate ? values[at * fields + field] : values[field * count + at]);
  const boxes = [];
  for (let at = 0; at < count; at++) {
    let score = 0;
    for (let field = 4; field < fields; field++) score = Math.max(score, read(field, at));
    if (score < THRESHOLD) continue;
    const w = read(2, at) / scale;
    const h = read(3, at) / scale;
    boxes.push({ x: read(0, at) / scale - w / 2, y: read(1, at) / scale - h / 2, w, h, score });
  }
  return boxes;
}

function merged(boxes) {
  /* The boxes with every one that overlaps a better-scored one by more
     than OVERLAP left out: one box a face. */
  const kept = [];
  for (const box of [...boxes].sort((a, b) => b.score - a.score)) {
    if (kept.every((other) => overlap(box, other) <= OVERLAP)) kept.push(box);
  }
  return kept;
}

function overlap(a, b) {
  const w = Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x));
  const h = Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
  const shared = w * h;
  return shared / (a.w * a.h + b.w * b.h - shared || 1);
}

function mainFace(faces, width, height) {
  /* The largest face nearest the middle: its area, less the further it
     stands from the picture's centre. */
  const weight = (face) => {
    const dx = (face.x + face.w / 2 - width / 2) / width;
    const dy = (face.y + face.h / 2 - height / 2) / height;
    return face.w * face.h * Math.exp(-4 * (dx * dx + dy * dy));
  };
  return faces.reduce((best, face) => (best && weight(best) >= weight(face) ? best : face), null);
}

function square(face, width, height) {
  /* The face's box as a square grown by MARGIN and lifted by LIFT, kept
     inside the picture. */
  const side = Math.min(Math.max(face.w, face.h) * MARGIN, width, height);
  const x = Math.min(Math.max(face.x + face.w / 2, side / 2), width - side / 2);
  const y = Math.min(Math.max(face.y + face.h / 2 - LIFT * face.h, side / 2), height - side / 2);
  return { left: x - side / 2, top: y - side / 2, side };
}
