import { describe, expect, it } from 'vitest';
import { lastYear, reportPath } from './exports';

describe('lastYear', () => {
    it('covers the whole previous calendar year', () => {
        expect(lastYear(new Date(2026, 0, 1))).toEqual({
            start: '2025-01-01',
            end: '2025-12-31',
        });
    });
});

describe('reportPath', () => {
    it('sends the period, the time zone and the language', () => {
        const path = reportPath('los-teoporos', {
            start: '2025-01-01',
            end: '2025-12-31',
            timeZone: 'Europe/Paris',
            lang: 'fr',
        });
        const url = new URL(path, 'http://app');
        expect(url.pathname).toBe('/api/fanfare/los-teoporos/report');
        expect(Object.fromEntries(url.searchParams)).toEqual({
            start: '2025-01-01',
            end: '2025-12-31',
            tz: 'Europe/Paris',
            lang: 'fr',
        });
    });
});
