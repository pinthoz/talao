// HEIC/HEIF photos (iPhones, some Android galleries) turned into JPEG here, in the
// browser: only Safari opens them itself, and the model reads JPEG, PNG and WebP.
// The decoder (libheif, about 3 MB) is fetched the first time one turns up.

const HEIF_TYPE = /^image\/hei[cf](-sequence)?$/i;
const HEIF_NAME = /\.hei[cf]$/i;
const HEIF_BRANDS = ["heic", "heix", "hevc", "hevx", "heim", "heis", "mif1", "msf1"];

/** HEIC by its type or its name: enough to let it into the batch, checked again when read. */
export function maybeHeif(file: File): boolean {
  return HEIF_TYPE.test(file.type) || HEIF_NAME.test(file.name);
}

/** HEIC by its type, its name or, when the browser gives no type, its first bytes. */
export async function isHeif(file: File): Promise<boolean> {
  if (maybeHeif(file)) return true;
  if (file.type && file.type !== "application/octet-stream") return false;
  try {
    const head = new Uint8Array(await file.slice(0, 12).arrayBuffer());
    const text = (from: number, to: number) => String.fromCharCode(...head.subarray(from, to));
    return text(4, 8) === "ftyp" && HEIF_BRANDS.includes(text(8, 12));
  } catch {
    return false;
  }
}

/** The photo as a JPEG when it is HEIC, any other photo as it is; null when a HEIC cannot be decoded. */
export async function asJpeg(file: File): Promise<File | null> {
  if (!(await isHeif(file))) return file;
  try {
    const { heicTo } = await import("heic-to/csp");
    // libheif applies the photo's rotation, so the JPEG is already upright.
    const jpeg = await heicTo({ blob: file, type: "image/jpeg", quality: 0.92 });
    const name = `${file.name.replace(HEIF_NAME, "") || "foto"}.jpg`;
    return new File([jpeg], name, { type: "image/jpeg", lastModified: file.lastModified });
  } catch {
    return null;
  }
}
