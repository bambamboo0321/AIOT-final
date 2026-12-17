// Photo -> JPEG blob small enough for POST /app/api/food/photo-candidates (contracts/food.md 4.4b).
// Stays in memory: nothing is stored, only the resized copy is sent.
export const PHOTO_MAX_BYTES = 4 * 1024 * 1024; // keep in step with FOOD_PHOTO_MAX_BYTES
const MAX_SIDE = 1280;
const TARGET_BYTES = 1.5 * 1024 * 1024;

export class PhotoReadError extends Error {}

export function fitSize(width, height, maxSide = MAX_SIDE) {
  const scale = Math.min(1, maxSide / Math.max(width, height));
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

async function decode(file) {
  if (typeof createImageBitmap === "function") {
    try { return await createImageBitmap(file, { imageOrientation: "from-image" }); } catch { /* fall through */ }
  }
  const url = URL.createObjectURL(file);
  try {
    return await new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new PhotoReadError("decode"));
      img.src = url;
    });
  } finally { URL.revokeObjectURL(url); }
}

const toBlob = (canvas, quality) =>
  new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));

export async function preparePhoto(file) {
  if (!file || !file.type.startsWith("image/")) throw new PhotoReadError("type");
  let source;
  try { source = await decode(file); } catch { throw new PhotoReadError("decode"); }
  const iw = source.naturalWidth || source.width;
  const ih = source.naturalHeight || source.height;
  let side = MAX_SIDE;
  for (let attempt = 0; attempt < 4; attempt += 1) {
    const { width, height } = fitSize(iw, ih, side);
    const canvas = document.createElement("canvas");
    canvas.width = width; canvas.height = height;
    canvas.getContext("2d").drawImage(source, 0, 0, width, height);
    const blob = await toBlob(canvas, 0.85);
    if (blob && blob.size <= TARGET_BYTES) return blob;
    if (blob && attempt === 3 && blob.size <= PHOTO_MAX_BYTES) return blob;
    side = Math.round(side * 0.75);
  }
  throw new PhotoReadError("size");
}
