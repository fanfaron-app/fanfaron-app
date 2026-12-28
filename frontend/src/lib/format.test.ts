import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    dateFormat,
    displayLocale,
    formatAmount,
    formatBytes,
    formatDate,
    formatDayMonth,
    formatDayRange,
    formatFullDateTime,
    formatList,
    formatPercent,
    formatRelative,
    formatTime,
    formatWeekday,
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
    vi.unstubAllEnvs();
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

describe('dateFormat', () => {
    it('makes a formatter once for the same locale and options', () => {
        browserLanguages(['fr-FR']);
        const first = dateFormat({ day: 'numeric', month: 'short' });
        expect(dateFormat({ day: 'numeric', month: 'short' })).toBe(first);
        expect(dateFormat({ day: 'numeric' })).not.toBe(first);
    });

    it('makes another formatter when the language changes', () => {
        browserLanguages([]);
        const french = dateFormat({ month: 'long' });
        runtime.locale = 'en';
        const english = dateFormat({ month: 'long' });
        expect(english).not.toBe(french);
        expect(english.format(new Date('2026-12-16T12:00:00Z'))).toBe(
            'December',
        );
    });

    it('makes another formatter when the device moves to another zone', () => {
        browserLanguages(['fr-FR']);
        const paris = dateFormat({ hour: '2-digit' });
        vi.spyOn(Date.prototype, 'getTimezoneOffset').mockReturnValue(-600);
        const sydney = dateFormat({ hour: '2-digit' });
        vi.restoreAllMocks();
        expect(sydney).not.toBe(paris);
    });

    it('makes another formatter for a zone with the same offset today', () => {
        // Paris and Lagos are both at UTC+1 in winter, not in summer.
        vi.useFakeTimers({ toFake: ['Date'] });
        vi.setSystemTime(new Date('2027-01-15T12:00:00Z'));
        browserLanguages(['fr-FR']);
        try {
            vi.stubEnv('TZ', 'Europe/Paris');
            expect(formatTime('2027-07-01T12:00:00Z')).toBe('14:00');
            vi.stubEnv('TZ', 'Africa/Lagos');
            expect(formatTime('2027-07-01T12:00:00Z')).toBe('13:00');
        } finally {
            vi.useRealTimers();
        }
    });

    it('writes an invalid date as the toLocale methods did', () => {
        browserLanguages(['fr-FR']);
        expect(formatTime('')).toBe('Invalid Date');
        expect(formatDate('not a date')).toBe('Invalid Date');
    });

    it('writes what the toLocale methods wrote', () => {
        browserLanguages(['fr-FR']);
        const iso = '2026-12-18T19:05:00Z';
        const date = new Date(iso);
        const locale = displayLocale();
        expect(formatTime(iso)).toBe(
            date.toLocaleTimeString(locale, {
                hour: '2-digit',
                minute: '2-digit',
            }),
        );
        expect(formatFullDateTime(iso)).toBe(
            date.toLocaleString(locale, {
                dateStyle: 'full',
                timeStyle: 'short',
            }),
        );
        expect(formatDate(iso)).toBe(
            date.toLocaleDateString(locale, {
                weekday: 'short',
                month: 'short',
                day: 'numeric',
                hour: '2-digit',
                minute: '2-digit',
            }),
        );
    });
});

describe('the year of a day', () => {
    beforeEach(() => {
        vi.useFakeTimers({ toFake: ['Date'] });
        vi.setSystemTime(new Date('2027-03-01T12:00:00Z'));
        browserLanguages(['fr-FR']);
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it('shows only when it is not this year', () => {
        expect(formatDayMonth('2027-07-05T12:00:00Z')).toBe('5 juillet');
        expect(formatDayMonth('2026-12-18T12:00:00Z')).toBe('18 décembre 2026');
        expect(formatWeekday('2027-03-09T12:00:00Z')).toBe('mar. 9 mars');
        expect(formatWeekday('2026-03-09T12:00:00Z')).toBe('lun. 9 mars 2026');
    });

    it('is the UTC year for an all-day event', () => {
        // 2027-01-01 at 00:00 UTC is still 2026 in New York.
        vi.stubEnv('TZ', 'America/New_York');
        expect(formatWeekday('2027-01-01T00:00:00Z', true)).toBe(
            'ven. 1 janv.',
        );
    });
});

describe('formatRelative', () => {
    const NOW = new Date('2027-03-01T12:00:00Z').getTime();

    beforeEach(() => {
        vi.useFakeTimers({ toFake: ['Date'] });
        vi.setSystemTime(NOW);
        runtime.locale = 'en';
        browserLanguages(['en-US']);
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it.for([
        [-59, '59 seconds ago'],
        [-60, '1 minute ago'],
        [-23 * 3600, '23 hours ago'],
        [-24 * 3600, 'yesterday'],
        [-29 * 86400, '29 days ago'],
        [-11 * 30 * 86400, '11 months ago'],
        [-2 * 365 * 86400, '2 years ago'],
        [2 * 3600, 'in 2 hours'],
    ] as const)('writes %i s from now as "%s"', ([seconds, text]) => {
        const iso = new Date(NOW + seconds * 1000).toISOString();
        expect(formatRelative(iso)).toBe(text);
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
