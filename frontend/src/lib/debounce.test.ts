import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { debounce } from '#lib/debounce.ts';

beforeEach(() => {
    vi.useFakeTimers();
});

afterEach(() => {
    vi.useRealTimers();
});

describe('debounce', () => {
    it('runs once the calls pause', () => {
        const fn = vi.fn();
        const debounced = debounce(fn, 100);
        debounced();
        vi.advanceTimersByTime(50);
        debounced();
        vi.advanceTimersByTime(99);
        expect(fn).not.toHaveBeenCalled();
        vi.advanceTimersByTime(1);
        expect(fn).toHaveBeenCalledOnce();
    });

    it('drops the waiting call once cancelled', () => {
        const fn = vi.fn();
        const debounced = debounce(fn, 100);
        debounced();
        debounced.cancel();
        vi.advanceTimersByTime(200);
        expect(fn).not.toHaveBeenCalled();
    });
});
