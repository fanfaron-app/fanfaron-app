import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { downscaleImage, MAX_EDGE } from './image-downscale';

/** A file of a given type, whose bytes are never decoded in these cases. */
function fileOf(name: string, type: string, size = 1024): File {
    return new File([new Uint8Array(size)], name, { type });
}

describe('downscaleImage', () => {
    it('leaves a PDF alone', async () => {
        const pdf = fileOf('part.pdf', 'application/pdf');

        expect(await downscaleImage(pdf, MAX_EDGE.attachment)).toBe(pdf);
    });

    it('leaves an animated GIF alone', async () => {
        // Drawing one to a canvas would silently flatten it to a still.
        const gif = fileOf('dance.gif', 'image/gif');

        expect(await downscaleImage(gif, MAX_EDGE.attachment)).toBe(gif);
    });

    it('returns the original where the browser cannot encode', async () => {
        // No OffscreenCanvas under the test environment, which is exactly the
        // fallback an older browser takes: the server still caps the size.
        const photo = fileOf('photo.jpg', 'image/jpeg');

        expect(await downscaleImage(photo, MAX_EDGE.receipt)).toBe(photo);
    });
});

describe('MAX_EDGE', () => {
    // Read from the backend rather than copied: shrinking to a cap the server
    // no longer uses would either re-encode everything a second time or ship
    // pixels that get thrown away, and neither shows up as a failure anywhere.
    it('mirrors the backend caps in services/images.py', () => {
        const source = readFileSync(
            join(
                import.meta.dirname,
                '../../../backend/src/fanfaron/services/images.py',
            ),
            'utf8',
        );
        const capOf = (name: string) => {
            const match = source.match(
                new RegExp(`^${name}_MAX_EDGE = (\\d+)$`, 'm'),
            );
            if (!match) throw new Error(`${name}_MAX_EDGE not found`);
            return Number(match[1]);
        };

        expect(MAX_EDGE).toEqual({
            avatar: capOf('AVATAR'),
            logo: capOf('LOGO'),
            attachment: capOf('ATTACHMENT'),
            receipt: capOf('RECEIPT'),
        });
    });
});
