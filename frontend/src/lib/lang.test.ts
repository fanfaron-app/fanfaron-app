import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { runInNewContext } from 'node:vm';
import { describe, expect, it } from 'vitest';
import { MANIFEST_FILE } from './manifest-link.ts';
import { baseLocale, locales, localStorageKey } from './paraglide/runtime.js';

describe('static/boot.js: language', () => {
    // It runs before the app, so it cannot import these: it repeats them.
    const script = readFileSync(
        join(import.meta.dirname, '../../static/boot.js'),
        'utf-8',
    );

    it('reads the key Paraglide writes', () => {
        expect(script).toContain(`'${localStorageKey}'`);
    });

    it('knows the same languages', () => {
        expect(script).toContain(
            `[${locales.map((locale) => `'${locale}'`).join(', ')}]`,
        );
    });

    it('falls back to the same language', () => {
        expect(script).toContain(`locale || '${baseLocale}'`);
    });

    it('links the manifest of the same file name', () => {
        expect(script).toContain(`/${MANIFEST_FILE.source}/`);
    });
});

/** Run the script in a page that supports the app, and return the language it
 *  sets and the manifest it links. */
function run(languages: string[], saved: string | null = null) {
    const script = readFileSync(
        join(import.meta.dirname, '../../static/boot.js'),
        'utf-8',
    );
    const attributes: Record<string, string> = {
        href: '/manifest-en.webmanifest',
    };
    const manifest = {
        getAttribute: (name: string) => attributes[name] ?? null,
        setAttribute: (name: string, value: string) => {
            attributes[name] = value;
        },
    };
    const document = {
        documentElement: { lang: 'fr', setAttribute: () => {} },
        querySelector: (selector: string) =>
            selector === 'link[rel="manifest"]' ? manifest : null,
    };
    const page = {
        document,
        navigator: { languages, userAgent: '' },
        localStorage: {
            getItem: (key: string) => (key === localStorageKey ? saved : null),
        },
        CSS: { supports: () => true, registerProperty: () => {} },
        addEventListener: () => {},
    };
    runInNewContext(script, { ...page, window: page });
    return { lang: document.documentElement.lang, manifest: attributes.href };
}

describe('the language set by static/boot.js', () => {
    it('takes the language picked on this device first', () => {
        expect(run(['fr'], 'de').lang).toBe('de');
    });

    it('takes the first language of the browser the app speaks', () => {
        expect(run(['ja', 'pt-PT', 'fr']).lang).toBe('pt-PT');
    });

    it('takes the base of a regional tag', () => {
        expect(run(['fr-CA']).lang).toBe('fr');
    });

    it('ignores a saved language the app does not speak', () => {
        expect(run(['it'], 'ja').lang).toBe('it');
    });

    it('falls back to English', () => {
        expect(run(['ja']).lang).toBe('en');
    });

    it('links the manifest of that language', () => {
        expect(run(['nl']).manifest).toBe('/manifest-nl.webmanifest');
    });
});

describe('pnpm check', () => {
    // The Paraglide CLI gets none of the options of vite.config.ts. Given its
    // own default strategy, it wrote a runtime that read the language from a
    // cookie, and the dev server served it until the next build.
    const root = join(import.meta.dirname, '../..');
    const config = readFileSync(join(root, 'vite.config.ts'), 'utf-8');
    const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf-8'));

    it('compiles the messages with the strategy of the Vite plugin', () => {
        const listed = /strategy: \[([^\]]*)\]/.exec(config)?.[1] ?? '';
        const strategy = listed.replace(/['\s]/g, '').split(',').join(' ');
        expect(pkg.scripts.check).toContain(`--strategy ${strategy} `);
    });
});
