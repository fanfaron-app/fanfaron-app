import { describe, expect, it, vi } from 'vitest';
import { apiFetch } from '#lib/api.ts';
import { qk, queryClient } from '#lib/query.ts';
import { setReachable } from '#lib/stores/network.ts';
import { load } from './+page';

vi.mock('#lib/api.ts', async (importOriginal) => ({
    ...(await importOriginal<typeof import('#lib/api.ts')>()),
    apiFetch: vi.fn(),
}));
vi.mock('#lib/offline/persister.ts', async (importOriginal) => ({
    ...(await importOriginal<typeof import('#lib/offline/persister.ts')>()),
    forgetPersisted: vi.fn(async () => {}),
}));

const params = { slug: 'brass', eventId: 'e1' };
const key = qk.event('brass', 'e1');

describe('the musicians of an event', () => {
    it('opens at once from the copy of the event page', async () => {
        queryClient.setQueryData(key, { event: { name: 'Parade' } });
        vi.mocked(apiFetch).mockClear();
        const data = await load({ params });
        expect(data.detail).toEqual({ event: { name: 'Parade' } });
        expect(apiFetch).not.toHaveBeenCalled();
        queryClient.removeQueries({ queryKey: key });
    });

    it('waits for the server once a write invalidated the copy', async () => {
        queryClient.setQueryData(key, { event: { name: 'Before' } });
        await queryClient.invalidateQueries({
            queryKey: key,
            refetchType: 'none',
        });
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(JSON.stringify({ event: { name: 'After' } })),
        );
        const data = await load({ params });
        expect(data.detail).toEqual({ event: { name: 'After' } });
        queryClient.removeQueries({ queryKey: key });
    });

    it('shows a copy a write invalidated while offline', async () => {
        // As the event page: the server cannot replace it.
        queryClient.setQueryData(key, { event: { name: 'Before' } });
        await queryClient.invalidateQueries({
            queryKey: key,
            refetchType: 'none',
        });
        setReachable(false);
        try {
            const data = await load({ params });
            expect(data.detail).toEqual({ event: { name: 'Before' } });
        } finally {
            setReachable(true);
            queryClient.removeQueries({ queryKey: key });
        }
    });

    it('never shows a copy a write invalidated while it counts as online', async () => {
        // As the event page: the copy predates the write. An outage the app
        // has not noticed yet ends here as one with no copy.
        queryClient.setQueryData(key, { event: { name: 'Before' } });
        await queryClient.invalidateQueries({
            queryKey: key,
            refetchType: 'none',
        });
        vi.mocked(apiFetch).mockRejectedValue(new TypeError('Failed to fetch'));
        await expect(load({ params })).rejects.toMatchObject({ status: 503 });
        vi.mocked(apiFetch).mockReset();
        queryClient.removeQueries({ queryKey: key });
    });

    it('goes back to the events when the server refuses', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(null, { status: 404 }),
        );
        await expect(load({ params })).rejects.toMatchObject({
            status: 302,
            location: '/fanfare/brass/events',
        });
        queryClient.removeQueries({ queryKey: key });
    });

    it('reports the network when the server cannot be reached', async () => {
        vi.mocked(apiFetch).mockRejectedValue(new TypeError('Failed to fetch'));
        await expect(load({ params })).rejects.toMatchObject({ status: 503 });
        vi.mocked(apiFetch).mockReset();
        queryClient.removeQueries({ queryKey: key });
    });
});
