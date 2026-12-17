import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { runInNewContext } from 'node:vm';
import { describe, expect, it, vi } from 'vitest';
import { locales, localStorageKey } from './paraglide/runtime.js';

const script = readFileSync(
    join(import.meta.dirname, '../../static/boot.js'),
    'utf-8',
);

interface FakeElement {
    tag: string;
    attributes: Record<string, string>;
    children: FakeElement[];
    listeners: Record<string, () => void>;
    textContent: string;
    parentNode: FakeElement | null;
    className?: string;
    rel?: string;
    as?: string;
    href?: string;
    id?: string;
    type?: string;
    setAttribute(name: string, value: string): void;
    getAttribute(name: string): string | null;
    appendChild(child: FakeElement): void;
    removeChild(child: FakeElement): void;
    querySelector(selector: string): FakeElement | null;
    addEventListener(type: string, listener: () => void): void;
}

/** A detached element with the few members the script uses. */
function element(tag: string): FakeElement {
    return {
        tag,
        attributes: {},
        children: [],
        listeners: {},
        textContent: '',
        parentNode: null,
        setAttribute(name, value) {
            this.attributes[name] = value;
        },
        getAttribute(name) {
            return this.attributes[name] ?? null;
        },
        appendChild(child) {
            child.parentNode = this;
            this.children.push(child);
        },
        removeChild(child) {
            this.children = this.children.filter((other) => other !== child);
            child.parentNode = null;
        },
        querySelector(selector) {
            return (
                this.children.find(
                    (child) => `.${child.className}` === selector,
                ) ?? null
            );
        },
        addEventListener(type, listener) {
            this.listeners[type] = listener;
        },
    };
}

/** The loading screen of app.html, with its bar. */
function bootScreen(): FakeElement {
    const boot = element('div');
    boot.id = 'boot';
    const track = element('div');
    track.className = 'boot-track';
    boot.appendChild(track);
    return boot;
}

/** Run the script in a fake page, and return the page's head and body. */
function run({
    oklch = true,
    registerProperty = true,
    userAgent = 'Mozilla/5.0 (X11; Linux x86_64) Chrome/159.0.0.0',
    languages = ['en-GB'] as string[],
    saved = null as string | null,
    loading = false,
    pathname = '/',
    native = false,
} = {}) {
    const head = element('head');
    const body = element('body');
    const boot = bootScreen();
    body.appendChild(boot);
    const listeners: Record<string, () => void> = {};
    const windowListeners: Record<string, () => void> = {};
    const reload = vi.fn();
    const document = {
        // What app.html serves, before boot.js sets the reader's language.
        documentElement: { lang: 'fr' },
        head,
        body: loading ? null : body,
        createElement: element,
        getElementById: (id: string) =>
            body.children.find((child) => child.id === id) ?? null,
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
        location: { reload, pathname },
        Capacitor: { isNativePlatform: () => native },
        addEventListener(type: string, listener: () => void) {
            windowListeners[type] = listener;
        },
    };
    runInNewContext(script, { ...page, window: page });
    if (loading) {
        document.body = body;
        listeners.DOMContentLoaded?.();
    }
    /** Dispatch an event on the window. */
    const fire = (type: string) => windowListeners[type]?.();
    return { head, body, boot, fire, reload };
}

/** The texts of the loading screen's children. */
function bootTexts(boot: FakeElement) {
    return boot.children.map((child) => child.textContent);
}

/** The text of the notice, or null when there is none. */
function notice(body: FakeElement) {
    const shown = body.children.find((child) => child.id === 'browser-check');
    return shown ? shown.children.map((child) => child.textContent) : null;
}

describe('static/boot.js: browser check', () => {
    it('leaves a recent browser alone', () => {
        const { head, body } = run();
        expect(notice(body)).toBeNull();
        expect(head.children.filter((c) => c.rel === 'stylesheet')).toEqual([]);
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

    it('takes the loading screen away when it covers the page', () => {
        const { body, boot } = run({ oklch: false });
        expect(body.children).not.toContain(boot);
    });

    it('says the app could not start, in place of the loading bar', () => {
        const { boot, fire, reload } = run();
        fire('unhandledrejection');
        expect(bootTexts(boot)).toEqual([
            "Fanfaron.app couldn't start. Check your connection, then reload.",
            'Reload',
        ]);
        expect(boot.children[0].attributes.role).toBe('alert');
        boot.children[1].listeners.click();
        expect(reload).toHaveBeenCalled();
    });

    it('says it once when the start fails twice', () => {
        const { boot, fire } = run();
        fire('unhandledrejection');
        fire('unhandledrejection');
        expect(boot.children).toHaveLength(2);
    });

    it('stays quiet once the app has started', () => {
        const { body, boot, fire } = run();
        body.removeChild(boot);
        fire('unhandledrejection');
        expect(boot.children.map((child) => child.className)).toEqual([
            'boot-track',
        ]);
    });

    it('says in every language that the app could not start', () => {
        expect(script.match(/\n {12}failed:/g)).toHaveLength(locales.length);
        expect(script.match(/\n {12}reload:/g)).toHaveLength(locales.length);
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

/** The addresses the script preloads, in order. */
function preloads(head: FakeElement) {
    return head.children
        .filter((child) => child.rel === 'preload' && child.as === 'fetch')
        .map((child) => child.href);
}

describe('static/boot.js: API preloads', () => {
    it('asks for the config and the session at once', () => {
        expect(preloads(run().head)).toEqual(['/api/config', '/api/auth/me']);
    });

    it('also on a page inside the app', () => {
        const { head } = run({ pathname: '/fanfare/krapos/events' });
        expect(preloads(head)).toEqual(['/api/config', '/api/auth/me']);
    });

    it('leaves the session out on a public page', () => {
        expect(preloads(run({ pathname: '/pricing' }).head)).toEqual([
            '/api/config',
        ]);
        expect(preloads(run({ pathname: '/legal/notice' }).head)).toEqual([
            '/api/config',
        ]);
    });

    it('asks for nothing in the Android app', () => {
        expect(preloads(run({ native: true }).head)).toEqual([]);
    });
});
