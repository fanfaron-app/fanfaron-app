import { beforeEach, describe, expect, it } from 'vitest';
import {
    formatDuration,
    formatTotal,
    parseDuration,
    setlistLength,
    tunesLength,
    tunesLine,
} from './duration';
import { overwriteGetLocale } from './paraglide/runtime.js';

beforeEach(() => {
    overwriteGetLocale(() => 'en');
});

describe('parseDuration', () => {
    it('reads minutes and seconds', () => {
        expect(parseDuration('4:30')).toEqual({ valid: true, seconds: 270 });
    });

    it('takes a dot or a comma for the colon', () => {
        expect(parseDuration('4.30')).toEqual({ valid: true, seconds: 270 });
        expect(parseDuration(' 12,05 ')).toEqual({ valid: true, seconds: 725 });
    });

    it('reads minutes alone as whole minutes', () => {
        expect(parseDuration('5')).toEqual({ valid: true, seconds: 300 });
    });

    it('reads an empty field as no duration', () => {
        expect(parseDuration('  ')).toEqual({ valid: true, seconds: null });
    });

    it.each(['4:75', '4:5', '0:00', '100:00', '4m30', '-4:30'])(
        'refuses %s',
        (text) => {
            expect(parseDuration(text)).toEqual({ valid: false });
        },
    );

    it('takes up to 99:59', () => {
        expect(parseDuration('99:59')).toEqual({ valid: true, seconds: 5999 });
    });
});

describe('formatDuration', () => {
    it('writes minutes and two-digit seconds', () => {
        expect(formatDuration(270)).toBe('4:30');
        expect(formatDuration(65)).toBe('1:05');
        expect(formatDuration(3599)).toBe('59:59');
    });
});

describe('formatTotal', () => {
    it('writes minutes and seconds under an hour', () => {
        expect(formatTotal(465)).toBe('7:45');
    });

    it('writes hours and minutes from an hour on', () => {
        expect(formatTotal(4325)).toBe('1 h 12 min');
    });

    it('rounds to the nearest minute', () => {
        expect(formatTotal(3630)).toBe('1 h 01 min');
        expect(formatTotal(3629)).toBe('1 h 00 min');
    });

    it('follows the language', () => {
        overwriteGetLocale(() => 'fr');
        expect(formatTotal(4325)).toBe('1 h 12');
    });
});

describe('setlistLength', () => {
    it('gives the total when every tune has a duration', () => {
        expect(
            setlistLength({
                tune_count: 2,
                duration_seconds: 465,
                untimed_count: 0,
            }),
        ).toBe('7:45');
    });

    it('says how many tunes the total leaves out', () => {
        expect(
            setlistLength({
                tune_count: 2,
                duration_seconds: 270,
                untimed_count: 1,
            }),
        ).toBe('4:30 · 1 with no duration');
    });

    it('says nothing when no tune has a duration', () => {
        expect(
            setlistLength({
                tune_count: 2,
                duration_seconds: 0,
                untimed_count: 2,
            }),
        ).toBeNull();
    });

    it('says nothing of an empty setlist', () => {
        expect(
            setlistLength({
                tune_count: 0,
                duration_seconds: 0,
                untimed_count: 0,
            }),
        ).toBeNull();
    });

    it('says nothing when the server sends no total', () => {
        expect(setlistLength({ tune_count: 3 })).toBeNull();
    });
});

describe('tunesLength', () => {
    it('adds up the tunes, a tune listed twice counting twice', () => {
        expect(
            tunesLength([
                { duration_seconds: 270 },
                { duration_seconds: 270 },
                { duration_seconds: null },
            ]),
        ).toBe('9:00 · 1 with no duration');
    });

    it('says nothing of tunes cached before they had a duration', () => {
        expect(tunesLength([{}, {}])).toBeNull();
    });
});

describe('tunesLine', () => {
    it('gives the count, then the length', () => {
        expect(tunesLine(2, '7:45')).toBe('2 tunes · 7:45');
    });

    it('gives the count alone when there is no length', () => {
        expect(tunesLine(1, null)).toBe('1 tune');
    });
});
