import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '#lib/api.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import { qk } from '#lib/query.ts';
import { announcementNeighborOptions } from './announcements';
import { instrumentsOptions } from './instruments';
import { expiredInvitationsOptions, musiciansOptions } from './musicians';
import { fetchPieceIndex } from './pieces';
import {
    announcementsProbeOptions,
    eventsProbeOptions,
    expensesProbeOptions,
    piecesProbeOptions,
} from './probes';
import { setlistOptions, setlistsOptions } from './setlists';

vi.mock('#lib/api.ts', () => ({ apiFetch: vi.fn() }));

/** Run an options' query function and return the path it fetched. */
async function fetchedPath(options: { queryFn?: unknown }): Promise<string> {
    vi.mocked(apiFetch).mockResolvedValueOnce(new Response('[]'));
    await (options.queryFn as () => Promise<unknown>)();
    return vi.mocked(apiFetch).mock.lastCall?.[0] as string;
}

beforeEach(() => {
    vi.mocked(apiFetch).mockReset();
});

describe('query options', () => {
    it('ask the lapsed invitations apart from the roster', async () => {
        const options = expiredInvitationsOptions('brass');

        expect(await fetchedPath(options)).toBe(
            '/api/fanfare/brass/musicians?expired=true',
        );
        expect(options.queryKey.slice(0, 2)).toEqual(
            musiciansOptions('brass').queryKey,
        );
    });

    it("fetch the band's own endpoints", async () => {
        expect(await fetchedPath(musiciansOptions('brass'))).toBe(
            '/api/fanfare/brass/musicians',
        );
        expect(await fetchedPath(instrumentsOptions('brass'))).toBe(
            '/api/fanfare/brass/instruments',
        );
        expect(await fetchedPath(expensesProbeOptions('brass'))).toBe(
            '/api/fanfare/brass/expenses?limit=1',
        );
        expect(await fetchedPath(eventsProbeOptions('brass'))).toBe(
            '/api/fanfare/brass/events?filter=all&limit=1',
        );
        expect(await fetchedPath(announcementsProbeOptions('brass'))).toBe(
            '/api/fanfare/brass/announcements?limit=1',
        );
    });

    it('fetch the setlists of one band, or of every band from the aggregated endpoint', async () => {
        expect(await fetchedPath(setlistsOptions('brass'))).toBe(
            '/api/fanfare/brass/setlists',
        );
        expect(await fetchedPath(setlistsOptions(ALL_SCOPE))).toBe(
            '/api/auth/setlists',
        );
    });

    it('fetch one setlist with its tunes', async () => {
        expect(await fetchedPath(setlistOptions('brass', 's1'))).toBe(
            '/api/fanfare/brass/setlists/s1',
        );
    });
});

/** A page of the piece list, as the API returns it. */
function piecePage(titles: string[], next: string | null): Response {
    const items = titles.map((title) => ({
        id: title,
        title,
        composer: null,
        is_active: true,
    }));
    return new Response(JSON.stringify({ items, next_cursor: next }));
}

describe('the piece probe', () => {
    it('asks for the first piece of the band, or of every band, that a filter keeps', async () => {
        expect(await fetchedPath(piecesProbeOptions('brass', 'all'))).toBe(
            '/api/fanfare/brass/pieces?limit=1',
        );
        expect(await fetchedPath(piecesProbeOptions('brass', 'archived'))).toBe(
            '/api/fanfare/brass/pieces?limit=1&active=false',
        );
        expect(await fetchedPath(piecesProbeOptions(ALL_SCOPE, 'active'))).toBe(
            '/api/auth/pieces?limit=1&active=true',
        );
    });

    it('is refreshed with the piece lists, apart from the lists themselves', () => {
        const key = piecesProbeOptions('brass', 'all').queryKey;

        expect(key.slice(0, 2)).toEqual(['pieces', 'brass']);
        expect(key).not.toEqual(qk.pieces('brass', '', 'all'));
        expect(key).not.toEqual(qk.pieceIndex('brass', 'all'));
        expect(key).not.toEqual(piecesProbeOptions('brass', 'active').queryKey);
    });
});

describe('the neighbours of an announcement', () => {
    it('asks for the next announcement in a direction', async () => {
        const options = announcementNeighborOptions('brass', 'a1', 'older');
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(JSON.stringify({ items: [{ id: 'a0' }] })),
        );

        expect(await (options.queryFn as () => Promise<unknown>)()).toEqual({
            id: 'a0',
        });
        expect(vi.mocked(apiFetch).mock.lastCall?.[0]).toBe(
            '/api/fanfare/brass/announcements?around_id=a1&direction=older&limit=1',
        );
    });

    it('finds none past the end of the list', async () => {
        const options = announcementNeighborOptions('brass', 'a1', 'newer');
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(JSON.stringify({ items: [] })),
        );

        expect(await (options.queryFn as () => Promise<unknown>)()).toBeNull();
    });

    it("is refreshed with the band's announcements", () => {
        const key = announcementNeighborOptions(
            'brass',
            'a1',
            'newer',
        ).queryKey;

        expect(key.slice(0, 2)).toEqual(qk.announcements('brass'));
    });
});

describe('the piece index', () => {
    it('follows the cursor to the last page', async () => {
        vi.mocked(apiFetch)
            .mockResolvedValueOnce(piecePage(['Caravan'], 'c1'))
            .mockResolvedValueOnce(piecePage(['Zombie'], null));
        const pieces = await fetchPieceIndex('brass', 'active');
        expect(pieces.map((p) => p.title)).toEqual(['Caravan', 'Zombie']);
        expect(vi.mocked(apiFetch).mock.calls.map((c) => c[0])).toEqual([
            '/api/fanfare/brass/pieces?limit=100&active=true',
            '/api/fanfare/brass/pieces?limit=100&active=true&cursor=c1',
        ]);
    });

    it('lists every piece, or only the archived ones', async () => {
        vi.mocked(apiFetch)
            .mockResolvedValueOnce(piecePage([], null))
            .mockResolvedValueOnce(piecePage([], null));
        await fetchPieceIndex('brass', 'all');
        await fetchPieceIndex('brass', 'archived');
        expect(vi.mocked(apiFetch).mock.calls.map((c) => c[0])).toEqual([
            '/api/fanfare/brass/pieces?limit=100',
            '/api/fanfare/brass/pieces?limit=100&active=false',
        ]);
    });

    it('stops on a cursor it has already followed', async () => {
        vi.mocked(apiFetch)
            .mockResolvedValueOnce(piecePage(['Caravan'], 'c1'))
            .mockResolvedValueOnce(piecePage(['Zombie'], 'c1'));
        const pieces = await fetchPieceIndex('brass', 'active');
        expect(pieces.map((p) => p.title)).toEqual(['Caravan', 'Zombie']);
        expect(apiFetch).toHaveBeenCalledTimes(2);
    });
});
