import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { MANIFEST_FILE } from './manifest-link.ts';
import { baseLocale, locales, localStorageKey } from './paraglide/runtime.js';

describe('static/lang.js', () => {
    // It runs before the app, so it cannot import these: it repeats them.
    const script = readFileSync(
        join(import.meta.dirname, '../../static/lang.js'),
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
