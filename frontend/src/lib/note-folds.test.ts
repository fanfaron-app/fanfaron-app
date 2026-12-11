import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    fingerprint,
    NOTE_FOLDS_KEY,
    NOTES_KEPT,
    rememberFold,
    wasUnfolded,
} from '#lib/note-folds.ts';

/** A local storage held in memory, as the test runner has none. */
function memoryStorage(): Storage {
    const items = new Map<string, string>();
    return {
        get length() {
            return items.size;
        },
        clear: () => items.clear(),
        getItem: (key) => items.get(key) ?? null,
        key: (index) => [...items.keys()][index] ?? null,
        removeItem: (key) => {
            items.delete(key);
        },
        setItem: (key, value) => {
            items.set(key, value);
        },
    };
}

beforeEach(() => {
    vi.stubGlobal('localStorage', memoryStorage());
});

afterEach(() => {
    vi.unstubAllGlobals();
});

describe('fingerprint', () => {
    it('gives the same print for the same text', () => {
        expect(fingerprint('Meet at 2 pm')).toBe(fingerprint('Meet at 2 pm'));
    });

    it('gives another print for another text', () => {
        expect(fingerprint('Meet at 2 pm')).not.toBe(
            fingerprint('Meet at 3 pm'),
        );
    });
});

describe('rememberFold', () => {
    it('keeps a note unfolded with its text', () => {
        rememberFold('event-1:public', 'Meet at 2 pm', true);
        expect(wasUnfolded('event-1:public', 'Meet at 2 pm')).toBe(true);
    });

    it('folds a note again when its text changes', () => {
        rememberFold('event-1:public', 'Meet at 2 pm', true);
        expect(wasUnfolded('event-1:public', 'Meet at 3 pm')).toBe(false);
    });

    it('keeps each note of an event apart', () => {
        rememberFold('event-1:public', 'Meet at 2 pm', true);
        expect(wasUnfolded('event-1:private', 'Meet at 2 pm')).toBe(false);
    });

    it('forgets a note folded again', () => {
        rememberFold('event-1:public', 'Meet at 2 pm', true);
        rememberFold('event-1:public', 'Meet at 2 pm', false);
        expect(wasUnfolded('event-1:public', 'Meet at 2 pm')).toBe(false);
    });

    it('keeps only the last notes unfolded', () => {
        for (let i = 0; i <= NOTES_KEPT; i++) {
            rememberFold(`event-${i}:public`, 'Notes', true);
        }
        expect(wasUnfolded('event-0:public', 'Notes')).toBe(false);
        expect(wasUnfolded(`event-${NOTES_KEPT}:public`, 'Notes')).toBe(true);
    });

    it('reads a damaged store as empty', () => {
        localStorage.setItem(NOTE_FOLDS_KEY, '{not json');
        expect(wasUnfolded('event-1:public', 'Notes')).toBe(false);
        rememberFold('event-1:public', 'Notes', true);
        expect(wasUnfolded('event-1:public', 'Notes')).toBe(true);
    });

    it('goes on without a storage', () => {
        vi.stubGlobal('localStorage', undefined);
        expect(() =>
            rememberFold('event-1:public', 'Notes', true),
        ).not.toThrow();
        expect(wasUnfolded('event-1:public', 'Notes')).toBe(false);
    });
});
