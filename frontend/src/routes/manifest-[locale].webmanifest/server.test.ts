import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { locales } from '#lib/paraglide/runtime.js';
import { GET } from './+server.ts';

const STATIC = join(import.meta.dirname, '../../../static');

/** The width and height a JPEG file declares, in its start-of-frame
 *  segment. */
function jpegSize(file: string): string {
    const data = readFileSync(file);
    let at = 2;
    while (at < data.length) {
        const marker = data[at + 1];
        const length = data.readUInt16BE(at + 2);
        // SOF0 to SOF15, without DHT (C4), JPG (C8) and DAC (CC).
        if (
            marker >= 0xc0 &&
            marker <= 0xcf &&
            ![0xc4, 0xc8, 0xcc].includes(marker)
        ) {
            return `${data.readUInt16BE(at + 7)}x${data.readUInt16BE(at + 5)}`;
        }
        at += 2 + length;
    }
    throw new Error(`${file}: no frame size`);
}

/** The manifest the endpoint answers for this language. */
async function fetchManifest(locale: string) {
    // biome-ignore lint/suspicious/noExplicitAny: only `params` is read.
    const response = await GET({ params: { locale } } as any);
    return {
        type: response.headers.get('content-type'),
        body: await response.json(),
    };
}

describe('manifest-[locale].webmanifest', () => {
    it.each(locales)('describes the app in %s', async (locale) => {
        const { type, body } = await fetchManifest(locale);
        expect(type).toBe('application/manifest+json');
        expect(body.lang).toBe(locale);
        expect(body.id).toBe('/');
        expect(body.name).toBe('fanfaron.app');
    });

    it.each(locales)(
        'shows screenshots of the declared size in %s',
        async (locale) => {
            const { body } = await fetchManifest(locale);
            const shots: { src: string; sizes: string; form_factor: string }[] =
                body.screenshots;
            // Chrome shows eight at most.
            expect(shots).toHaveLength(8);
            expect(
                shots.filter((s) => s.form_factor === 'narrow'),
            ).toHaveLength(4);
            expect(shots.filter((s) => s.form_factor === 'wide')).toHaveLength(
                4,
            );
            // Chrome leaves out a screenshot whose size is not the one declared.
            for (const shot of shots) {
                expect(jpegSize(join(STATIC, shot.src))).toBe(shot.sizes);
            }
        },
    );

    it('answers 404 for an unknown language', async () => {
        await expect(fetchManifest('xx')).rejects.toMatchObject({
            status: 404,
        });
    });
});
