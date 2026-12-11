import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    displayLocale,
    formatAmount,
    formatBytes,
    formatDayRange,
    formatList,
    formatPercent,
} from './format';

const runtime = vi.hoisted(() => ({ locale: 'fr' }));

vi.mock('#lib/paraglide/runtime.js', () => ({
    getLocale: () => runtime.locale,
}));

/** Pretend the browser prefers these languages. */
function browserLanguages(languages: string[]) {
    vi.stubGlobal('navigator', { languages });
}

beforeEach(() => {
    runtime.locale = 'fr';
});

afterEach(() => {
    vi.unstubAllGlobals();
});

describe('displayLocale', () => {
    it('follows the app language, not the browser language', () => {
        browserLanguages(['en-US', 'en']);
        expect(displayLocale()).toBe('fr');
    });

    it('keeps the region of a browser language that matches the app', () => {
        runtime.locale = 'en';
        browserLanguages(['fr-FR', 'en-GB', 'en-US']);
        expect(displayLocale()).toBe('en-GB');
    });

    it('matches the language whatever the case of the tag', () => {
        browserLanguages(['FR-ca']);
        expect(displayLocale()).toBe('FR-ca');
    });

    it('falls back to the app language without a browser', () => {
        vi.stubGlobal('navigator', undefined);
        expect(displayLocale()).toBe('fr');
    });
});

describe('formatters', () => {
    it('write amounts in the app language', () => {
        browserLanguages(['en-US']);
        expect(formatAmount(2400)).toBe('24,00 €');
    });

    it('write a percentage in the app language', () => {
        browserLanguages(['fr-FR']);
        // ICU picks the space: a no-break one, thin in recent versions.
        expect(formatPercent(50)).toMatch(/^50[\u00a0\u202f]%$/);
        runtime.locale = 'en';
        browserLanguages(['en-GB']);
        expect(formatPercent(100)).toBe('100%');
    });

    it('keep the decimals asked for in a percentage', () => {
        browserLanguages(['fr-FR']);
        expect(formatPercent(50, { decimals: 1, fixed: true })).toMatch(
            /^50,0[\u00a0\u202f]%$/,
        );
        expect(formatPercent(50, { decimals: 1 })).toMatch(
            /^50[\u00a0\u202f]%$/,
        );
    });

    it('write a file size with its unit in the app language', () => {
        browserLanguages(['fr-FR']);
        expect(formatBytes(10 * 1024 * 1024)).toMatch(/^10[\u00a0\u202f]Mo$/);
        expect(formatBytes(1.5 * 1024 * 1024 * 1024)).toMatch(
            /^1,5[\u00a0\u202f]Go$/,
        );
        expect(formatBytes(820 * 1024)).toMatch(/^820[\u00a0\u202f]ko$/);
        // Below 10, one decimal: a small file does not read as nothing.
        expect(formatBytes(500)).toMatch(/^0,5[\u00a0\u202f]ko$/);
        // The unit follows the rounded value.
        expect(formatBytes(1024 ** 3 - 1)).toMatch(/^1[\u00a0\u202f]Go$/);
        runtime.locale = 'en';
        browserLanguages(['en-GB']);
        expect(formatBytes(10 * 1024 * 1024)).toBe('10 MB');
    });

    it('write a span of days with its year once, when both days share it', () => {
        browserLanguages(['fr-FR']);
        const options = {
            weekday: 'short',
            day: 'numeric',
            month: 'long',
            year: 'numeric',
        } as const;
        const day = (iso: string) => ({ iso, allDay: true });

        expect(
            formatDayRange(day('2027-02-12'), day('2027-02-13'), options),
        ).toBe('ven. 12 février → sam. 13 février 2027');
        expect(
            formatDayRange(day('2026-12-31'), day('2027-01-01'), options),
        ).toBe('jeu. 31 décembre 2026 → ven. 1 janvier 2027');
        expect(
            formatDayRange(day('2027-02-12'), day('2027-02-12'), options),
        ).toBe('ven. 12 février 2027');
    });

    it('join a list in the app language', () => {
        browserLanguages(['en-US']);
        expect(formatList(['A', 'B', 'C'])).toBe('A, B et C');
    });
});

describe('sources', () => {
    // A formatter given no locale uses the browser language, which can differ
    // from the app language: "5 days ago" in a French page. Reading the time
    // zone with `resolvedOptions()` formats nothing, so it is allowed.
    const root = join(import.meta.dirname, '..');
    const browserLocale =
        /(?:Intl\.\w+|\.toLocale\w*String)\(\s*(?:undefined\s*[,)]|\)(?!\.resolvedOptions\(\)))/;

    /** Every source file under src, generated code excluded. */
    function sources(dir: string): string[] {
        return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
            const path = join(dir, entry.name);
            if (entry.isDirectory()) {
                return entry.name === 'paraglide' ? [] : sources(path);
            }
            return /\.(ts|svelte)$/.test(entry.name) &&
                !entry.name.endsWith('.test.ts')
                ? [path]
                : [];
        });
    }

    it('never format with the browser locale', () => {
        const offenders = sources(root)
            .filter((path) => browserLocale.test(readFileSync(path, 'utf-8')))
            .map((path) => relative(root, path));
        expect(offenders).toEqual([]);
    });
});
