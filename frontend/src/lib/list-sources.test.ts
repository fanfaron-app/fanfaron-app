import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '#lib/api.ts';
import { EVENT_TYPES } from '#lib/eventTypes.ts';
import {
    neighborItemHref,
    neighborOrFallback,
    neighborsIn,
} from '#lib/list-neighbors.svelte.ts';
import {
    announcementListSource,
    eventListSource,
    expenseListFilters,
    expenseListSource,
    pieceFilter,
    pieceListSource,
} from '#lib/list-sources.ts';
import { savedPage } from '#lib/offline/persister.ts';
import { ApiError, qk } from '#lib/query.ts';
import { setReachable } from '#lib/stores/network.ts';

vi.mock('#lib/api.ts', () => ({ apiFetch: vi.fn() }));
vi.mock('#lib/offline/persister.ts', async (importOriginal) => ({
    ...(await importOriginal<typeof import('#lib/offline/persister.ts')>()),
    savedPage: vi.fn(),
}));

/** A page as the paged endpoints answer it. */
function page(items: unknown[], next: string | null = null): Response {
    return new Response(JSON.stringify({ items, next_cursor: next }));
}

/** The URL of the only request made. */
function requested(): string {
    return vi.mocked(apiFetch).mock.calls[0][0] as string;
}

describe('announcementListSource', () => {
    it('reads the aggregated list as a single page', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(JSON.stringify([{ id: 'a' }])),
        );
        const source = announcementListSource('all');
        expect(source.queryKey).toEqual(qk.announcements('all'));
        expect(await source.queryFn(null)).toEqual({
            items: [{ id: 'a' }],
            next: null,
        });
        expect(requested()).toBe('/api/auth/announcements');
    });

    it('pages through a band', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(page([{ id: 'a' }], 'c2'));
        const result = await announcementListSource('brass').queryFn('c1');
        expect(result).toEqual({ items: [{ id: 'a' }], next: 'c2' });
        expect(requested()).toBe(
            '/api/fanfare/brass/announcements?limit=20&cursor=c1',
        );
    });

    it('fails on an error answer', async () => {
        vi.mocked(apiFetch).mockResolvedValue(
            new Response('', { status: 500 }),
        );
        // An ApiError, so retryQuery never asks again after a refusal.
        await expect(
            announcementListSource('all').queryFn(null),
        ).rejects.toEqual(new ApiError(500));
        await expect(
            announcementListSource('brass').queryFn(null),
        ).rejects.toEqual(new ApiError(500));
    });
});

describe('eventListSource', () => {
    const filters = {
        filter: 'ended' as const,
        statuses: ['CONFIRMED'],
        typeIds: ['BUSKING'],
    };

    it('keys on the filters the list shows', () => {
        expect(eventListSource('brass', filters).queryKey).toEqual(
            qk.events('brass', {
                filter: 'ended',
                statuses: ['CONFIRMED'],
                typeIds: ['BUSKING'],
            }),
        );
    });

    it('asks the aggregated feed with the filters', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(page([]));
        await eventListSource('all', filters).queryFn('c1');
        expect(requested()).toBe(
            '/api/auth/events?filter=ended&limit=20&status=CONFIRMED&event_type=BUSKING&cursor=c1',
        );
    });

    it('sends no type filter when every type is picked', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(page([]));
        await eventListSource('brass', {
            ...filters,
            typeIds: [...EVENT_TYPES],
        }).queryFn('c1');
        expect(requested()).toBe(
            '/api/fanfare/brass/events?filter=ended&limit=20&status=CONFIRMED&cursor=c1',
        );
    });

    it('asks a few events over first, then whole pages', async () => {
        vi.mocked(apiFetch).mockImplementation(async () => page([]));
        await eventListSource('brass', filters).queryFn(null);
        expect(requested()).toContain('filter=ended&limit=3&');
        await eventListSource('brass', {
            ...filters,
            filter: 'upcoming',
        }).queryFn(null);
        expect(vi.mocked(apiFetch).mock.calls[1][0]).toContain(
            'filter=upcoming&limit=20&',
        );
    });

    describe('reaching an event', () => {
        const reaching = { ...filters, through: 'e7' };

        afterEach(() => {
            setReachable(true);
        });

        it('has its own entry in the cache', () => {
            expect(eventListSource('brass', reaching).queryKey).toEqual(
                qk.events('brass', { ...filters, through: 'e7' }),
            );
            expect(
                eventListSource('brass', { ...filters, through: null })
                    .queryKey,
            ).toEqual(eventListSource('brass', filters).queryKey);
        });

        it('asks the first page to reach the event, not the next ones', async () => {
            vi.mocked(apiFetch).mockImplementation(async () => page([]));
            await eventListSource('brass', reaching).queryFn(null);
            await eventListSource('brass', reaching).queryFn('c1');
            const urls = vi.mocked(apiFetch).mock.calls.map((call) => call[0]);
            expect(urls[0]).toMatch(/limit=3&.*&through=e7$/);
            expect(urls[1]).not.toContain('through');
        });

        it('falls back on the first page as it opens, offline', async () => {
            vi.mocked(apiFetch)
                .mockImplementationOnce(async () => {
                    setReachable(false);
                    throw new TypeError('Failed to fetch');
                })
                .mockResolvedValueOnce(page([{ id: 'e1' }]));
            const first = await eventListSource('brass', reaching).queryFn(
                null,
            );
            expect(first.items).toEqual([{ id: 'e1' }]);
            expect(vi.mocked(apiFetch).mock.calls[1][0]).not.toContain(
                'through',
            );
        });

        it('fails as it is when the server answers', async () => {
            vi.mocked(apiFetch).mockResolvedValueOnce(
                new Response('{}', { status: 500 }),
            );
            await expect(
                eventListSource('brass', reaching).queryFn(null),
            ).rejects.toEqual(new ApiError(500));
            expect(apiFetch).toHaveBeenCalledTimes(1);
        });
    });
});

describe('expenseListFilters', () => {
    it('reads the filters from the address', () => {
        const url = new URL(
            'http://x/e?status=REIMBURSED&event_id=e1&musician_id=m1',
        );
        expect(expenseListFilters(url)).toEqual({
            status: 'REIMBURSED',
            eventId: 'e1',
            musicianId: 'm1',
        });
    });

    it('shows every status by default', () => {
        expect(expenseListFilters(new URL('http://x/e'))).toEqual({
            status: '',
            eventId: null,
            musicianId: null,
        });
    });
});

describe('expenseListSource', () => {
    const filters = { status: 'PENDING', eventId: 'e1', musicianId: 'm1' };

    it('filters a band on everything', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(page([]));
        const source = expenseListSource('brass', filters);
        expect(source.queryKey).toEqual(qk.expenses('brass', filters));
        await source.queryFn('c1');
        expect(requested()).toBe(
            '/api/fanfare/brass/expenses?status=PENDING&event_id=e1&musician_id=m1&limit=20&cursor=c1',
        );
    });

    it('filters the aggregated list on the status only', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(page([]));
        const source = expenseListSource('all', filters);
        expect(source.queryKey).toEqual(
            qk.expenses('all', { status: 'PENDING' }),
        );
        await source.queryFn(null);
        expect(requested()).toBe('/api/auth/expenses?status=PENDING&limit=20');
    });

    it('sends no status when there is none', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(page([]));
        await expenseListSource('brass', {
            status: '',
            eventId: null,
            musicianId: null,
        }).queryFn(null);
        expect(requested()).toBe('/api/fanfare/brass/expenses?limit=20');
    });
});

describe('pieceListSource', () => {
    it('asks for the active pieces of a band', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(page([]));
        const source = pieceListSource('brass', '', 'active');
        expect(source.queryKey).toEqual(qk.pieces('brass', '', 'active'));
        await source.queryFn(null);
        expect(requested()).toBe(
            '/api/fanfare/brass/pieces?limit=20&active=true',
        );
    });

    it('searches every piece of every band', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(page([]));
        await pieceListSource('all', 'café', 'all').queryFn('c1');
        expect(requested()).toBe(
            '/api/auth/pieces?limit=20&search=caf%C3%A9&cursor=c1',
        );
    });

    it('asks for the archived pieces of a band', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(page([]));
        await pieceListSource('brass', '', 'archived').queryFn(null);
        expect(requested()).toBe(
            '/api/fanfare/brass/pieces?limit=20&active=false',
        );
    });

    it('serves a next page from the copy kept offline when the server is out of reach', async () => {
        vi.mocked(apiFetch).mockRejectedValue(new TypeError('offline'));
        vi.mocked(savedPage).mockResolvedValue({ items: ['b'], next: null });
        const source = pieceListSource('brass', '', 'active');
        expect(await source.queryFn('c1')).toEqual({
            items: ['b'],
            next: null,
        });
        expect(savedPage).toHaveBeenCalledWith(source.queryKey, 'c1');
    });

    it('fails when the copy does not hold the page', async () => {
        const error = new TypeError('offline');
        vi.mocked(apiFetch).mockRejectedValue(error);
        vi.mocked(savedPage).mockResolvedValue(undefined);
        await expect(
            pieceListSource('brass', '', 'active').queryFn('c1'),
        ).rejects.toBe(error);
    });

    it('never serves the first page or a refused one from the copy', async () => {
        vi.mocked(savedPage).mockResolvedValue({ items: ['b'], next: null });
        vi.mocked(apiFetch).mockRejectedValue(new TypeError('offline'));
        await expect(
            pieceListSource('brass', '', 'active').queryFn(null),
        ).rejects.toThrow('offline');
        vi.mocked(apiFetch).mockResolvedValue(
            new Response(null, { status: 403 }),
        );
        await expect(
            pieceListSource('brass', '', 'active').queryFn('c1'),
        ).rejects.toBeInstanceOf(ApiError);
        expect(savedPage).not.toHaveBeenCalled();
    });
});

describe('pieceFilter', () => {
    it('shows the active pieces, every piece in a search, or the archives', () => {
        expect(pieceFilter({ query: '', showArchived: false })).toBe('active');
        expect(pieceFilter({ query: 'x', showArchived: false })).toBe('all');
        expect(pieceFilter({ query: '', showArchived: true })).toBe('archived');
        expect(pieceFilter({ query: 'x', showArchived: true })).toBe(
            'archived',
        );
    });
});

describe('neighborOrFallback', () => {
    const found = neighborsIn(
        [{ id: 'p', fanfare_slug: 'turbo' }, { id: 'd' }],
        'd',
    );
    const missing = neighborsIn([{ id: 'p' }], 'd');

    it('takes the list when it holds the detail', () => {
        expect(neighborOrFallback(found, 'previous', 'x')).toEqual({
            id: 'p',
            fanfare_slug: 'turbo',
        });
        expect(neighborOrFallback(found, 'next', 'x')).toBeNull();
    });

    it('falls back when the list lacks the detail', () => {
        expect(neighborOrFallback(missing, 'next', 'x')).toEqual({ id: 'x' });
        expect(neighborOrFallback(missing, 'next', null)).toBeNull();
    });

    it('falls back while there is no list', () => {
        expect(
            neighborOrFallback(neighborsIn(undefined, 'd'), 'previous', 'x'),
        ).toEqual({ id: 'x' });
    });
});

describe('neighborsIn', () => {
    const items = [{ id: 'a' }, { id: 'b' }, { id: 'c' }];

    it('finds the items around one in the middle', () => {
        expect(neighborsIn(items, 'b')).toEqual({
            found: true,
            previous: { id: 'a' },
            next: { id: 'c' },
            first: { id: 'a' },
        });
    });

    it('has nothing past either end', () => {
        expect(neighborsIn(items, 'a').previous).toBeNull();
        expect(neighborsIn(items, 'c').next).toBeNull();
    });

    it('finds nothing without an id or a list', () => {
        expect(neighborsIn(items, null).found).toBe(false);
        expect(neighborsIn(items, 'z').found).toBe(false);
        expect(neighborsIn(undefined, 'a').found).toBe(false);
    });
});

describe('neighborItemHref', () => {
    it('goes to the neighbour in its own band', () => {
        expect(
            neighborItemHref(
                'events',
                { id: 'e2', fanfare_slug: 'turbo' },
                { isAll: true, slug: 'brass' },
            ),
        ).toBe('/fanfare/all/events/e2?f=turbo');
    });

    it('stays in the band shown when the item names none', () => {
        expect(
            neighborItemHref(
                'events',
                { id: 'e2' },
                { isAll: false, slug: 'brass' },
            ),
        ).toBe('/fanfare/brass/events/e2');
    });

    it('has no address without a neighbour', () => {
        expect(
            neighborItemHref('events', null, { isAll: false, slug: 'brass' }),
        ).toBeNull();
    });
});
