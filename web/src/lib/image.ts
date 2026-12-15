// The photo, decoded once: EXIF orientation applied (as the browser shows it).
// Everything the page needs comes from that one decode: whether it lies on its
// side, what is sent to the model, and, once the server says how it turned it
// (rotation_ccw, counter-clockwise, as PIL's ROTATE_90), the thumbnail, the
// photo kept in the history and the upright photo shown. JPEGs are encoded with
// toBlob / convertToBlob, which do not hold up the page as toDataURL does.

/** Photos larger than this, or wider than UPLOAD_SIDE, are re-encoded as JPEG
 *  before they are sent (a 12 MP phone photo is 3–8 MB). The model reads at most
 *  about 1 MP (app/engine.py MAX_PIXELS) of the receipt cropped from the photo,
 *  so 2560 px on the long side reads as well as the original. */
export const SHRINK_ABOVE = 1.5 * 1024 * 1024;
/** A re-encoded copy must stay under this (the site takes bodies up to 4.5 MB). */
const UPLOAD_MAX = 4 * 1024 * 1024;
const UPLOAD_SIDE = 2560;
const VIEW_SIDE = 2400;
const PHOTO_SIDE = 1600;
const THUMB_SIDE = 480;

type Surface = HTMLCanvasElement | OffscreenCanvas;

let offscreen: boolean | undefined;
function canOffscreen(): boolean {
  if (offscreen === undefined) {
    try { offscreen = typeof OffscreenCanvas !== "undefined" && Boolean(new OffscreenCanvas(1, 1).getContext("2d")); } catch { offscreen = false; }
  }
  return offscreen;
}

function surface(width: number, height: number): Surface {
  if (canOffscreen()) return new OffscreenCanvas(width, height);
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  return canvas;
}

/** The source drawn turned by rotationCcw, at most maxSide on its long side. */
function draw(source: CanvasImageSource, width: number, height: number, rotationCcw: number, maxSide: number): Surface {
  const scale = Math.min(1, maxSide / Math.max(width, height));
  const w = Math.round(width * scale);
  const h = Math.round(height * scale);
  const turned = rotationCcw === 90 || rotationCcw === 270;
  const out = surface(turned ? h : w, turned ? w : h);
  // Both kinds of canvas have the same 2D drawing calls.
  const context = (out as HTMLCanvasElement).getContext("2d");
  if (!context) throw new Error("no 2d context");
  context.imageSmoothingQuality = "high";
  context.translate(out.width / 2, out.height / 2);
  context.rotate((-rotationCcw * Math.PI) / 180);
  context.drawImage(source, -w / 2, -h / 2, w, h);
  return out;
}

async function encode(canvas: Surface, quality: number): Promise<Blob | null> {
  try {
    if ("convertToBlob" in canvas) return await canvas.convertToBlob({ type: "image/jpeg", quality });
    return await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));
  } catch {
    return null;
  }
}

const dataUrl = (blob: Blob) => new Promise<string>((resolve) => {
  const reader = new FileReader();
  reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
  reader.onerror = () => resolve("");
  reader.readAsDataURL(blob);
});

export interface OpenedPhoto {
  /** Wider than tall: the server will turn it upright first. */
  landscape: boolean;
  /** What to send to the model: the file itself, or a smaller JPEG of it. */
  upload: Blob;
  /** A small upright JPEG (data URL) for the history's lists. */
  thumb: (rotationCcw: number) => Promise<string>;
  /** The upright photo as a JPEG data URL, about 1600 px, kept in the history. */
  photo: (rotationCcw: number) => Promise<string>;
  /** The upright photo, large, as an object URL (revoke it when done). */
  uprightUrl: (rotationCcw: number) => Promise<string | null>;
  /** Let go of the decoded pixels. */
  close: () => void;
}

/** Decode the photo once; null when the browser cannot open it (HEIC outside Safari). */
export async function openPhoto(file: Blob): Promise<OpenedPhoto | null> {
  let kept: Surface;
  let landscape: boolean;
  let oversize: boolean;
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    try {
      landscape = bitmap.width > bitmap.height;
      oversize = Math.max(bitmap.width, bitmap.height) > UPLOAD_SIDE;
      // Kept at the largest size any use needs, so the full decode can go at once.
      kept = draw(bitmap, bitmap.width, bitmap.height, 0, UPLOAD_SIDE);
    } finally {
      bitmap.close?.();
    }
  } catch {
    return null;
  }

  // The 2560 px copy is already decoded: sent instead of the file whenever it is
  // smaller (the file stays when it is the smaller of the two).
  let upload: Blob = file;
  if (oversize || file.size > SHRINK_ABOVE) {
    for (const quality of [0.9, 0.8, 0.7]) {
      const blob = await encode(kept, quality);
      if (blob && blob.size <= UPLOAD_MAX) { if (blob.size < file.size) upload = blob; break; }
    }
  }

  let closed = false;
  const turned = async (rotationCcw: number, maxSide: number, quality: number) => {
    if (closed) return null;
    try { return await encode(draw(kept, kept.width, kept.height, rotationCcw, maxSide), quality); } catch { return null; }
  };
  return {
    landscape,
    upload,
    thumb: async (rotationCcw) => { const blob = await turned(rotationCcw, THUMB_SIDE, 0.7); return blob ? dataUrl(blob) : ""; },
    photo: async (rotationCcw) => { const blob = await turned(rotationCcw, PHOTO_SIDE, 0.82); return blob ? dataUrl(blob) : ""; },
    uprightUrl: async (rotationCcw) => { const blob = await turned(rotationCcw, VIEW_SIDE, 0.9); return blob ? URL.createObjectURL(blob) : null; },
    close: () => {
      if (closed) return;
      closed = true;
      kept.width = 0;
      kept.height = 0;
    },
  };
}
