import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    Countdown,
    formatWait,
    retryAfterSeconds,
    waitKey,
} from '#lib/wait.svelte.ts';

describe('formatWait', () => {
    it('says seconds alone under a minute', () => {
        expect(formatWait(45)).toBe('45 s');
    });

    it('says minutes and seconds', () => {
        expect(formatWait(272)).toBe('4 min 32 s');
    });

    it('drops the seconds on a round minute', () => {
        expect(formatWait(900)).toBe('15 min');
    });
});

describe('retryAfterSeconds', () => {
    const refused = (headers: Record<string, string>) =>
        new Response(null, { status: 429, headers });

    it('reads the wait the server gave', () => {
        expect(retryAfterSeconds(refused({ 'Retry-After': '272' }))).toBe(272);
    });

    it('is zero when nothing says how long, as with nginx', () => {
        expect(retryAfterSeconds(refused({}))).toBe(0);
    });

    it('is zero for a date, which this API never sends', () => {
        expect(
            retryAfterSeconds(
                refused({ 'Retry-After': 'Wed, 21 Oct 2026 07:28:00 GMT' }),
            ),
        ).toBe(0);
    });
});

describe('Countdown', () => {
    beforeEach(() => {
        vi.useFakeTimers();
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it('counts down to zero and stops there', () => {
        const wait = new Countdown();
        wait.start(3);
        expect(wait.remaining).toBe(3);

        vi.advanceTimersByTime(1000);
        expect(wait.remaining).toBe(2);

        vi.advanceTimersByTime(5000);
        expect(wait.remaining).toBe(0);
    });

    it('keeps to the clock when its ticks come late', () => {
        // A tab in the background has its timers slowed: the time left still
        // follows the deadline, not the number of ticks.
        const wait = new Countdown();
        wait.start(60);

        vi.setSystemTime(Date.now() + 40_000);
        vi.advanceTimersByTime(1000);

        expect(wait.remaining).toBe(19);
    });

    it('drops what was left when stopped', () => {
        const wait = new Countdown();
        wait.start(30);
        wait.stop();

        expect(wait.remaining).toBe(0);
    });

    it('holds only for the identifier it was started for', () => {
        const wait = new Countdown();
        wait.start(30, waitKey('06 12 34 56 78'));

        expect(wait.holds(waitKey('0612345678'))).toBe(true);
        expect(wait.holds(waitKey('0698765432'))).toBe(false);
    });

    it('does not start on a wait of nothing', () => {
        const wait = new Countdown();
        wait.start(0);

        expect(wait.remaining).toBe(0);
    });
});

describe('waitKey', () => {
    it('ignores spacing, separators and case', () => {
        expect(waitKey('06 12.34-56 (78)')).toBe(waitKey('0612345678'));
        expect(waitKey('Jo@Example.org')).toBe(waitKey('jo@example.org'));
    });
});
