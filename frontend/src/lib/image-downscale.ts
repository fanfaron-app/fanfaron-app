// Shrink images in the browser, before they are uploaded.
//
// The backend already caps every stored image (services/images.py), but it does
// so *after* receiving it — so on a slow link we were paying full price for
// pixels that were about to be thrown away. A phone photo goes from several
// megabytes to a couple hundred kilobytes here, which is worth more to someone
// on two bars of signal than any progress bar.
//
// Caps and quality mirror the backend's, and a WebP already within its cap is
// passed through untouched there, so nothing is encoded twice.

/** Longest edge kept, per use. Mirrors services/images.py. */
export const MAX_EDGE = {
    avatar: 512,
    logo: 1024,
    attachment: 2048,
    receipt: 3000,
} as const;

export const DEFAULT_QUALITY = 0.82;
/** Receipts are read, not viewed: their small print survives poorly at the
 * quality that is plenty for a photograph. */
export const RECEIPT_QUALITY = 0.92;

const WEBP_TYPE = 'image/webp';

// Animated GIFs are excluded on purpose: drawing one to a canvas would silently
// drop the animation.
const RESIZABLE_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);

/** Swap a filename's extension for the one matching the encoded type. */
export function renameTo(name: string, type: string): string {
    const extension = type === WEBP_TYPE ? '.webp' : `.${type.split('/')[1]}`;
    const dot = name.lastIndexOf('.');
    return (dot === -1 ? name : name.slice(0, dot)) + extension;
}

/** Shrink an image to fit `maxEdge`, or return it untouched.
 *
 * Never throws and never enlarges. Anything that isn't a still image, anything
 * the browser can't decode, and any result that came out bigger than what we
 * started from is returned as-is — the server caps sizes anyway, so failing
 * here only costs bandwidth, never the upload. */
export async function downscaleImage(
    file: File,
    maxEdge: number,
    quality: number = DEFAULT_QUALITY,
): Promise<File> {
    if (!RESIZABLE_TYPES.has(file.type)) return file;
    if (typeof OffscreenCanvas === 'undefined') return file;

    let bitmap: ImageBitmap;
    try {
        // Phones record orientation in EXIF rather than rotating pixels, and a
        // canvas draws the raw pixels: without this, portraits end up sideways.
        bitmap = await createImageBitmap(file, {
            imageOrientation: 'from-image',
        });
    } catch {
        return file;
    }

    try {
        const scale = Math.min(
            1,
            maxEdge / Math.max(bitmap.width, bitmap.height),
        );
        const width = Math.round(bitmap.width * scale);
        const height = Math.round(bitmap.height * scale);

        const canvas = new OffscreenCanvas(width, height);
        const context = canvas.getContext('2d');
        if (!context) return file;
        context.drawImage(bitmap, 0, 0, width, height);

        // A browser without WebP encoding silently falls back to PNG, so the
        // name follows whatever actually came out rather than what we asked for.
        const blob = await canvas.convertToBlob({ type: WEBP_TYPE, quality });
        if (blob.size >= file.size) return file;

        return new File([blob], renameTo(file.name, blob.type), {
            type: blob.type,
            lastModified: file.lastModified,
        });
    } catch {
        return file;
    } finally {
        bitmap.close();
    }
}
