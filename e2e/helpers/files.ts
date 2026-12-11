/** Real files to upload, one per format the app accepts.
 *
 * Uploads are identified by their bytes rather than by the type the client
 * declares, so a step can no longer hand the API a few characters under a
 * content type of its choosing. These are genuine — a one-pixel image, a PDF
 * with a trailer — encoded here so a test needs no fixture on disk.
 */

const decode = (base64: string): Buffer => Buffer.from(base64, 'base64');

export const PNG = decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGOoCNAAAAI0APHlrLKsAAAAAElFTkSuQmCC',
);

export const WEBP = decode(
    'UklGRjQAAABXRUJQVlA4ICgAAACQAQCdASoBAAEAAUAmJZgCdLoAA5gA/vCbQ/4DdfFtMv0fmXJznAAA',
);

export const GIF = decode(
    'R0lGODdhAQABAIEAAHhQKAAAAAAAAAAAACwAAAAAAQABAAAIBAABBAQAOw==',
);

export const JPEG = decode(
    '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAABAAEDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDlqKKK8c9Q/9k=',
);

/** One blank page, so that a viewer has something to draw. */
export const PDF = Buffer.from(
    '%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Root 1 0 R/Size 4>>\n%%EOF',
);

/** An ID3 tag, which is how a tagged MP3 opens. */
export const MP3 = Buffer.concat([
    Buffer.from('ID3\x03\x00\x00\x00\x00\x00\x00', 'latin1'),
    Buffer.alloc(32),
]);

export const BY_EXTENSION: Record<
    string,
    { mimeType: string; buffer: Buffer }
> = {
    png: { mimeType: 'image/png', buffer: PNG },
    jpg: { mimeType: 'image/jpeg', buffer: JPEG },
    webp: { mimeType: 'image/webp', buffer: WEBP },
    gif: { mimeType: 'image/gif', buffer: GIF },
    pdf: { mimeType: 'application/pdf', buffer: PDF },
    mp3: { mimeType: 'audio/mpeg', buffer: MP3 },
};
