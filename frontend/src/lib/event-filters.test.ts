import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
    activeFilterCount,
    conflictsShown,
    DEFAULT_STATUSES,
    defaultFilters,
    filtersHideEvents,
    passesFilters,
    rememberConflicts,
    rememberedFilters,
    rememberFilters,
    seesDeleted,
    startingFilters,
    statusChoices,
    writeFilters,
} from './event-filters';
import { EVENT_TYPES } from './eventTypes';

/** A storage of this test's own, as the tests run outside a browser. */
function fakeStorage(): Storage {
    const items = new Map<string, string>();
    return {
        getItem: (key) => items.get(key) ?? null,
        setItem: (key, value) => {
            items.set(key, value);
        },
        removeItem: (key) => {
            items.delete(key);
        },
        clear: () => items.clear(),
        key: (index) => [...items.keys()][index] ?? null,
        get length() {
            return items.size;
        },
    };
}

beforeEach(() => {
    vi.stubGlobal('localStorage', fakeStorage());
});

describe('event filters kept per band', () => {
    it('keeps a band its own filters', () => {
        rememberFilters('turbo', {
            statuses: ['CONFIRMED'],
            typeIds: ['CONTRACT'],
        });
        expect(rememberedFilters('turbo', false)).toEqual({
            statuses: ['CONFIRMED'],
            typeIds: ['CONTRACT'],
        });
        expect(rememberedFilters('beat', false)).toBeNull();
    });

    it('keeps nothing for the default filters', () => {
        rememberFilters('turbo', {
            statuses: ['CONFIRMED'],
            typeIds: ['CONTRACT'],
        });
        rememberFilters('turbo', defaultFilters());
        expect(rememberedFilters('turbo', false)).toBeNull();
    });

    it('drops values the app no longer knows', () => {
        localStorage.setItem(
            'event-filters:turbo',
            JSON.stringify({
                statuses: ['CONFIRMED', 'GONE'],
                typeIds: ['CONTRACT', 'GONE'],
            }),
        );
        expect(rememberedFilters('turbo', false)).toEqual({
            statuses: ['CONFIRMED'],
            typeIds: ['CONTRACT'],
        });
    });

    it('ignores what it cannot read', () => {
        localStorage.setItem('event-filters:turbo', '{not json');
        expect(rememberedFilters('turbo', false)).toBeNull();
    });

    it('keeps the statuses when the types are no longer known', () => {
        localStorage.setItem(
            'event-filters:turbo',
            JSON.stringify({ statuses: ['CANCELLED'], typeIds: ['GONE'] }),
        );
        expect(rememberedFilters('turbo', false)).toEqual({
            statuses: ['CANCELLED'],
            typeIds: [...EVENT_TYPES],
        });
    });
});

describe('the filters a page opens with', () => {
    it('takes the link filters over the kept ones', () => {
        rememberFilters('turbo', {
            statuses: ['CANCELLED'],
            typeIds: ['CONTRACT'],
        });
        expect(
            startingFilters(
                new URLSearchParams('status=CONFIRMED'),
                'turbo',
                false,
            ),
        ).toEqual({ statuses: ['CONFIRMED'], typeIds: [...EVENT_TYPES] });
        expect(startingFilters(new URLSearchParams(), 'turbo', false)).toEqual({
            statuses: ['CANCELLED'],
            typeIds: ['CONTRACT'],
        });
        expect(startingFilters(new URLSearchParams(), 'beat', false)).toEqual(
            defaultFilters(),
        );
    });

    it('reads an empty or unknown link filter as the default', () => {
        expect(
            startingFilters(
                new URLSearchParams('status=GONE&type='),
                'turbo',
                false,
            ),
        ).toEqual(defaultFilters());
    });

    it('writes only the filters that differ from the defaults', () => {
        const params = new URLSearchParams('status=CANCELLED&type=CONTRACT');
        writeFilters(params, defaultFilters());
        expect(params.toString()).toBe('');
        writeFilters(params, {
            statuses: [...DEFAULT_STATUSES, 'CANCELLED'],
            typeIds: ['CONTRACT'],
        });
        expect(params.get('status')).toBe('PENDING,CONFIRMED,CANCELLED');
        expect(params.get('type')).toBe('CONTRACT');
    });
});

describe('activeFilterCount', () => {
    it('is zero for the defaults', () => {
        expect(activeFilterCount(DEFAULT_STATUSES, EVENT_TYPES)).toBe(0);
    });

    it('counts each status added or removed and each type left out', () => {
        expect(
            activeFilterCount(['CONFIRMED', 'CANCELLED'], EVENT_TYPES.slice(2)),
        ).toBe(4);
    });
});

describe('filtersHideEvents', () => {
    it('is false for the defaults', () => {
        const { statuses, typeIds } = defaultFilters();
        expect(filtersHideEvents(statuses, typeIds)).toBe(false);
    });

    it('is false when a status is only added', () => {
        expect(
            filtersHideEvents(
                [...DEFAULT_STATUSES, 'CANCELLED'],
                [...EVENT_TYPES],
            ),
        ).toBe(false);
    });

    it('is true when a default status is left out', () => {
        expect(filtersHideEvents(['CONFIRMED'], [...EVENT_TYPES])).toBe(true);
    });

    it('is true when a type is left out', () => {
        expect(filtersHideEvents([...DEFAULT_STATUSES], ['REHEARSAL'])).toBe(
            true,
        );
    });
});

describe('passesFilters', () => {
    const rehearsal = {
        confirmation_status: 'CONFIRMED',
        event_type: 'REHEARSAL',
    };
    const untyped = { confirmation_status: 'PENDING', event_type: null };

    it('keeps an event whose status and type are ticked', () => {
        expect(passesFilters(rehearsal, defaultFilters())).toBe(true);
    });

    it('leaves out an event whose status is not ticked', () => {
        const filters = { statuses: ['PENDING'], typeIds: [...EVENT_TYPES] };
        expect(passesFilters(rehearsal, filters)).toBe(false);
    });

    it('leaves out an event whose type is not ticked', () => {
        const filters = {
            statuses: [...DEFAULT_STATUSES],
            typeIds: ['BUSKING'],
        };
        expect(passesFilters(rehearsal, filters)).toBe(false);
        expect(passesFilters(untyped, filters)).toBe(false);
    });

    it('reads every type ticked, or none, as no type filter', () => {
        const every = {
            statuses: [...DEFAULT_STATUSES],
            typeIds: [...EVENT_TYPES],
        };
        const none = { statuses: [...DEFAULT_STATUSES], typeIds: [] };
        expect(passesFilters(untyped, every)).toBe(true);
        expect(passesFilters(untyped, none)).toBe(true);
    });
});

describe('clashes shown per band', () => {
    it('shows them by default', () => {
        expect(conflictsShown('turbo')).toBe(true);
    });

    it('keeps them hidden in the band they were hidden in', () => {
        rememberConflicts('turbo', false);
        expect(conflictsShown('turbo')).toBe(false);
        expect(conflictsShown('beat')).toBe(true);
    });

    it('keeps nothing once they show again', () => {
        rememberConflicts('turbo', false);
        rememberConflicts('turbo', true);
        expect(localStorage.length).toBe(0);
        expect(conflictsShown('turbo')).toBe(true);
    });

    it('shows them when the storage is blocked', () => {
        vi.stubGlobal('localStorage', {
            getItem: () => {
                throw new Error('blocked');
            },
        });
        expect(conflictsShown('turbo')).toBe(true);
    });
});

describe('the deleted events', () => {
    it('are offered to the board only', () => {
        expect(statusChoices(true)).toContain('DELETED');
        expect(statusChoices(false)).not.toContain('DELETED');
    });

    it('are seen by the board of the band, or of any band in the whole agenda', () => {
        const bands = [
            { slug: 'turbo', is_board: true },
            { slug: 'beat', is_board: false },
        ];
        expect(seesDeleted('turbo', bands)).toBe(true);
        expect(seesDeleted('beat', bands)).toBe(false);
        expect(seesDeleted('all', bands)).toBe(true);
        expect(seesDeleted('all', bands.slice(1))).toBe(false);
    });

    it('leave the filters of someone who left the board', () => {
        rememberFilters('turbo', {
            statuses: ['CONFIRMED', 'DELETED'],
            typeIds: [...EVENT_TYPES],
        });
        expect(rememberedFilters('turbo', true)?.statuses).toEqual([
            'CONFIRMED',
            'DELETED',
        ]);
        expect(rememberedFilters('turbo', false)?.statuses).toEqual([
            'CONFIRMED',
        ]);
        expect(
            startingFilters(new URLSearchParams('status=DELETED'), 'x', false),
        ).toEqual(defaultFilters());
    });

    it('pass by being deleted, whatever their status was', () => {
        const deleted = {
            confirmation_status: 'CONFIRMED',
            event_type: 'REHEARSAL',
            deleted_at: '2027-01-01T12:00:00Z',
        };
        const typeIds = [...EVENT_TYPES];
        expect(passesFilters(deleted, defaultFilters())).toBe(false);
        expect(passesFilters(deleted, { statuses: ['DELETED'], typeIds })).toBe(
            true,
        );
        expect(
            passesFilters(
                { ...deleted, deleted_at: null },
                { statuses: ['DELETED'], typeIds },
            ),
        ).toBe(false);
    });
});
