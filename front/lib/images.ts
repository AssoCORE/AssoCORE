import { formatBytes } from "@/lib/format";

/** An image ready to send: the original, or a smaller copy made in the browser. */
export type FittedImage = { file: File; note: string | null };

// Past this size a photo shows no more detail on any screen the app targets.
const MAX_SIDE = 2560;

/**
 * Returns `file` as is when it fits `maxBytes`. A larger photo is scaled down
 * and re-encoded (WebP, or JPEG where the browser can't write WebP) until it
 * fits, the way chat apps do: the backend re-encodes it anyway. Returns null
 * when it can't: not an image, an animated GIF (a canvas keeps one frame), or
 * still too large at a size worth keeping.
 */
export async function fitImage(
  file: File,
  maxBytes: number
): Promise<FittedImage | null> {
  if (file.size <= maxBytes) return { file, note: null };
  if (!/^image\/(jpeg|png|webp|bmp|avif|heic|heif)$/.test(file.type))
    return null;
  let bitmap: ImageBitmap;
  try {
    // Applies the EXIF orientation, which the re-encoded copy no longer carries.
    bitmap = await createImageBitmap(file);
  } catch {
    return null;
  }
  try {
    let scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
    let quality = 0.85;
    for (let attempt = 0; attempt < 8; attempt++) {
      const blob = await encode(bitmap, scale, quality);
      if (blob && blob.size <= maxBytes) {
        const ext = blob.type === "image/webp" ? "webp" : "jpg";
        const name = `${file.name.replace(/\.[^.]+$/, "")}.${ext}`;
        return {
          file: new File([blob], name, { type: blob.type }),
          note: `${file.name} compressée (${formatBytes(file.size)} → ${formatBytes(blob.size)})`,
        };
      }
      if (quality > 0.65) quality -= 0.1;
      else scale *= 0.75;
    }
    return null;
  } finally {
    bitmap.close();
  }
}

async function encode(
  bitmap: ImageBitmap,
  scale: number,
  quality: number
): Promise<Blob | null> {
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  const webp = await toBlob(canvas, "image/webp", quality);
  // A browser that can't write WebP returns a PNG, larger than the original.
  if (webp?.type === "image/webp") return webp;
  return toBlob(canvas, "image/jpeg", quality);
}

function toBlob(canvas: HTMLCanvasElement, type: string, quality: number) {
  return new Promise<Blob | null>((resolve) =>
    canvas.toBlob(resolve, type, quality)
  );
}

/** Fits every image of `files`; the others pass through untouched. */
export async function fitImages(files: File[], maxBytes: number) {
  const kept: File[] = [];
  const notes: string[] = [];
  const rejected: File[] = [];
  for (const file of files) {
    if (!file.type.startsWith("image/") || file.size <= maxBytes) {
      kept.push(file);
      continue;
    }
    const fitted = await fitImage(file, maxBytes);
    if (!fitted) rejected.push(file);
    else {
      kept.push(fitted.file);
      if (fitted.note) notes.push(fitted.note);
    }
  }
  return { kept, notes, rejected };
}
