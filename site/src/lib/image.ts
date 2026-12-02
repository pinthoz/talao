// The photo as the model read it: EXIF orientation applied (as the browser shows
// it), then the server's turn (rotation_ccw, counter-clockwise, as PIL's ROTATE_90).

async function uprightCanvas(file: Blob, rotationCcw: number, maxSide: number): Promise<HTMLCanvasElement> {
  const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  const width = Math.round(bitmap.width * scale);
  const height = Math.round(bitmap.height * scale);
  const turned = rotationCcw === 90 || rotationCcw === 270;
  const canvas = document.createElement("canvas");
  canvas.width = turned ? height : width;
  canvas.height = turned ? width : height;
  const context = canvas.getContext("2d")!;
  context.translate(canvas.width / 2, canvas.height / 2);
  context.rotate((-rotationCcw * Math.PI) / 180);
  context.drawImage(bitmap, -width / 2, -height / 2, width, height);
  bitmap.close?.();
  return canvas;
}

export async function isLandscape(file: Blob): Promise<boolean> {
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const landscape = bitmap.width > bitmap.height;
    bitmap.close?.();
    return landscape;
  } catch {
    return false;
  }
}

/** A small upright JPEG (data URL) for the archive. */
export async function makeThumb(file: Blob, rotationCcw = 0): Promise<string> {
  try { return (await uprightCanvas(file, rotationCcw, 480)).toDataURL("image/jpeg", 0.7); } catch { return ""; }
}

/** The upright photo, large, as an object URL (revoke it when done). */
export async function uprightPhotoUrl(file: Blob, rotationCcw: number): Promise<string | null> {
  try {
    const canvas = await uprightCanvas(file, rotationCcw, 2400);
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
    return blob ? URL.createObjectURL(blob) : null;
  } catch {
    return null;
  }
}

/** The upright photo as a JPEG data URL, about 1600 px, for the history. */
export async function makePhoto(file: Blob, rotationCcw = 0): Promise<string> {
  try { return (await uprightCanvas(file, rotationCcw, 1600)).toDataURL("image/jpeg", 0.82); } catch { return ""; }
}
