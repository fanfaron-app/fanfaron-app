import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { pieceSearch } from '#lib/stores/pieceSearch.svelte.ts';

beforeEach(() => {
    vi.useFakeTimers();
    pieceSearch.reset();
});

afterEach(() => {
    vi.useRealTimers();
});

describe('pieceSearch', () => {
    it('searches once typing pauses', () => {
        pieceSearch.start();
        pieceSearch.input(' car');
        expect(pieceSearch.text).toBe(' car');
        expect(pieceSearch.query).toBe('');
        vi.advanceTimersByTime(250);
        expect(pieceSearch.query).toBe('car');
    });

    it('shows every piece again once closed', () => {
        pieceSearch.start();
        pieceSearch.input('car');
        pieceSearch.stop();
        vi.advanceTimersByTime(250);
        expect(pieceSearch.open).toBe(false);
        expect(pieceSearch.text).toBe('');
        expect(pieceSearch.query).toBe('');
    });

    it('starts each visit with the inactive pieces hidden, unless asked for', () => {
        pieceSearch.inactiveToggle().onclick?.({} as MouseEvent);
        expect(pieceSearch.showInactive).toBe(true);
        expect(pieceSearch.inactiveToggle().pressed).toBe(true);
        pieceSearch.reset();
        expect(pieceSearch.showInactive).toBe(false);
        pieceSearch.reset(true);
        expect(pieceSearch.showInactive).toBe(true);
    });

    it('hands the focus back to the magnifier once, after a close', () => {
        pieceSearch.start();
        pieceSearch.stop();
        expect(pieceSearch.takeFocusBack()).toBe(true);
        expect(pieceSearch.takeFocusBack()).toBe(false);
        pieceSearch.stop();
        expect(pieceSearch.takeFocusBack()).toBe(false);
    });
});
