import { readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// What crawlers read: they do not run the app, so only app.html reaches them.
const root = join(import.meta.dirname, '../..');
const html = readFileSync(join(root, 'src/app.html'), 'utf-8');
const fr = JSON.parse(readFileSync(join(root, 'messages/fr.json'), 'utf-8'));

/** The content of a meta tag of app.html, by its property or name. */
function meta(key: string): string | undefined {
    const tag = new RegExp(
        `<meta (?:property|name)="${key}" content="([^"]*)"`,
    ).exec(html);
    return tag?.[1];
}

describe('app.html', () => {
    it('describes the app in the words of the About page', () => {
        expect(meta('description')).toBe(fr.about_description);
        expect(meta('og:description')).toBe(fr.about_description);
    });

    it('gives a link preview its title, image and language', () => {
        expect(meta('og:title')).toBe('Fanfaron.app');
        expect(meta('og:type')).toBe('website');
        expect(meta('og:locale')).toBe('fr_FR');
        expect(meta('twitter:card')).toBe('summary_large_image');
        // Crawlers need an absolute address.
        expect(meta('og:image')).toBe('https://fanfaron.app/og-image.png');
    });

    it('has a title before the app runs', () => {
        // Each page replaces it once the app runs: Svelte writes
        // document.title, so there is never a second one.
        expect(html.match(/<title>([^<]*)<\/title>/g)).toEqual([
            '<title>Fanfaron.app</title>',
        ]);
    });

    it('does not claim every page is the home page', () => {
        expect(meta('og:url')).toBeUndefined();
        expect(html).not.toContain('rel="canonical"');
    });

    it('serves an image the messaging apps accept', () => {
        // WhatsApp refuses an image of 600 kB or more.
        const image = statSync(join(root, 'static/og-image.png'));
        expect(image.size).toBeLessThan(600 * 1024);
        expect(meta('og:image:width')).toBe('1200');
        expect(meta('og:image:height')).toBe('630');
    });
});
