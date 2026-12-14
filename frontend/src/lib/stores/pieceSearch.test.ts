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

    it('starts each visit out of the archives, unless asked for', () => {
        pieceSearch.archivesToggle().onclick?.({} as MouseEvent);
        expect(pieceSearch.showArchived).toBe(true);
        expect(pieceSearch.archivesToggle().pressed).toBe(true);
        pieceSearch.reset();
        expect(pieceSearch.showArchived).toBe(false);
        pieceSearch.reset(true);
        expect(pieceSearch.showArchived).toBe(true);
    });

    it('keeps the archives when cleared for another band', () => {
        pieceSearch.archivesToggle().onclick?.({} as MouseEvent);
        pieceSearch.start();
        pieceSearch.input('car');
        vi.advanceTimersByTime(250);
        pieceSearch.clear();
        expect(pieceSearch.open).toBe(false);
        expect(pieceSearch.query).toBe('');
        expect(pieceSearch.showArchived).toBe(true);
        expect(pieceSearch.takeFocusBack()).toBe(false);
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
