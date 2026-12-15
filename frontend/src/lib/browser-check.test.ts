import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { runInNewContext } from 'node:vm';
import { describe, expect, it } from 'vitest';
import { locales, localStorageKey } from './paraglide/runtime.js';

const script = readFileSync(
    join(import.meta.dirname, '../../static/browser-check.js'),
    'utf-8',
);

interface FakeElement {
    tag: string;
    attributes: Record<string, string>;
    children: FakeElement[];
    textContent: string;
    rel?: string;
    href?: string;
    id?: string;
    setAttribute(name: string, value: string): void;
    appendChild(child: FakeElement): void;
}

/** A detached element with the few members the script uses. */
function element(tag: string): FakeElement {
    return {
        tag,
        attributes: {},
        children: [],
        textContent: '',
        setAttribute(name, value) {
            this.attributes[name] = value;
        },
        appendChild(child) {
            this.children.push(child);
        },
    };
}

/** Run the script in a fake page, and return the page's head and body. */
function run({
    oklch = true,
    registerProperty = true,
    userAgent = 'Mozilla/5.0 (X11; Linux x86_64) Chrome/159.0.0.0',
    languages = ['en-GB'] as string[],
    saved = null as string | null,
    loading = false,
} = {}) {
    const head = element('head');
    const body = element('body');
    const listeners: Record<string, () => void> = {};
    const document = {
        // What app.html serves, which lang.js changes only when it can run.
        documentElement: { lang: 'fr' },
        head,
        body: loading ? null : body,
        createElement: element,
        addEventListener(type: string, listener: () => void) {
            listeners[type] = listener;
        },
    };
    const page = {
        CSS: {
            supports: () => oklch,
            registerProperty: registerProperty ? () => {} : undefined,
        },
        document,
        navigator: { userAgent, languages },
        localStorage: {
            getItem: (key: string) => (key === localStorageKey ? saved : null),
        },
    };
    runInNewContext(script, { ...page, window: page });
    if (loading) {
        document.body = body;
        listeners.DOMContentLoaded?.();
    }
    return { head, body };
}

/** The text of the notice, or null when there is none. */
function notice(body: FakeElement) {
    const shown = body.children.find((child) => child.id === 'browser-check');
    return shown ? shown.children.map((child) => child.textContent) : null;
}

describe('static/browser-check.js', () => {
    it('leaves a recent browser alone', () => {
        const { head, body } = run();
        expect(notice(body)).toBeNull();
        expect(head.children).toHaveLength(0);
    });

    it('covers the page in a browser without oklch()', () => {
        const { head, body } = run({ oklch: false });
        expect(notice(body)).toEqual([
            'Update needed',
            'This browser is too old for Fanfaron.app. Update it, or open fanfaron.app in a more recent browser.',
        ]);
        expect(head.children[0].href).toBe('/browser-check.css');
    });

    it('asks the Android app to update its WebView', () => {
        const { body } = run({
            oklch: false,
            userAgent:
                'Mozilla/5.0 (Linux; Android 9; K; wv) Chrome/90.0.4430.91',
        });
        expect(notice(body)?.[1]).toContain('Android System WebView');
    });

    it('covers the page in a browser without registered properties', () => {
        const { body } = run({ registerProperty: false });
        expect(notice(body)?.[0]).toBe('Update needed');
    });

    it('speaks the language picked on this device first', () => {
        const { body } = run({ oklch: false, saved: 'de', languages: ['fr'] });
        expect(notice(body)?.[0]).toBe('Update erforderlich');
    });

    it('then speaks the language of the browser', () => {
        const { body } = run({ oklch: false, languages: ['ja', 'fr-BE'] });
        expect(notice(body)?.[0]).toBe('Mise à jour nécessaire');
    });

    it('falls back to English', () => {
        const { body } = run({
            oklch: false,
            saved: 'toString',
            languages: ['ja'],
        });
        expect(notice(body)?.[0]).toBe('Update needed');
    });

    it('waits for the body when it runs in the head', () => {
        const { body } = run({ oklch: false, loading: true });
        expect(notice(body)?.[0]).toBe('Update needed');
    });

    it('reads the key Paraglide writes', () => {
        expect(script).toContain(`'${localStorageKey}'`);
    });

    it('knows every language of the app', () => {
        for (const locale of locales) {
            expect(script).toContain(
                locale.includes('-') ? `'${locale}': {` : `${locale}: {`,
            );
        }
    });
});
