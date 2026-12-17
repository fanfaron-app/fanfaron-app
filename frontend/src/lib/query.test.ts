import {
    focusManager,
    hashKey,
    MutationObserver,
    notifyManager,
    QueryObserver,
    skipToken,
} from '@tanstack/svelte-query';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '#lib/api.ts';
import { forgetPersisted, restoredFromDevice } from '#lib/offline/persister.ts';
import {
    ApiError,
    apiQuery,
    DeviceCopyError,
    ensureDetail,
    fetchDetail,
    fetchFresh,
    fetchServerFirst,
    followUp,
    loadDetail,
    persister,
    qk,
    queryClient,
    queryErrorMessage,
    retryQuery,
    serverData,
    serverDataFailed,
    startDetail,
    warmQuery,
} from './query';

vi.mock('#lib/api.ts', () => ({ apiFetch: vi.fn() }));
const { legacyServed } = vi.hoisted(() => ({
    legacyServed: new Set<string>(),
}));
vi.mock('#lib/offline/legacy.ts', () => ({
    servedFromLegacy: (path: string) => legacyServed.has(path),
}));
vi.mock('#lib/offline/persister.ts', async (importOriginal) => ({
    ...(await importOriginal<typeof import('#lib/offline/persister.ts')>()),
    forgetPersisted: vi.fn(async () => {}),
    restoredFromDevice: vi.fn(() => false),
}));

describe('retryQuery', () => {
    it('never retries what the server has already settled', () => {
        // A 4xx is a statement about the request, not about the link: asking
        // twice more only delays the error the screen has to show anyway, and
        // on a 401 it delays the login that would fix it.
        for (const status of [400, 401, 403, 404, 409, 422, 429]) {
            expect(retryQuery(0, new ApiError(status))).toBe(false);
        }
    });

    it('retries a server fault and a network throw', () => {
        // The two failures another radio window can plausibly fix. They only
        // help because reads declare `networkMode: "always"`: under
        // `offlineFirst` these retries were paused rather than run, and a paused
        // retry never settles.
        for (const status of [500, 502, 503, 504]) {
            expect(retryQuery(0, new ApiError(status))).toBe(true);
        }
        expect(retryQuery(0, new TypeError('Failed to fetch'))).toBe(true);
        expect(
            retryQuery(0, new DOMException('Deadline', 'TimeoutError')),
        ).toBe(true);
    });

    it('gives up after a bounded number of attempts', () => {
        // What makes the wait bounded: offline with nothing cached, three fast
        // failures and about a second and a half, then the screen says so.
        expect(retryQuery(1, new TypeError('Failed to fetch'))).toBe(true);
        expect(retryQuery(2, new TypeError('Failed to fetch'))).toBe(false);
        expect(retryQuery(9, new ApiError(503))).toBe(false);
    });
});

describe('queryErrorMessage', () => {
    const fallback = () => 'fallback';

    it('shows the message of the refusal code', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(
            Response.json({ code: 'billing_not_open' }, { status: 409 }),
        );
        const err = await apiQuery('/quote').catch((e: unknown) => e);
        expect(err).toBeInstanceOf(ApiError);
        expect(queryErrorMessage(err, fallback)).toBe(
            'Subscriptions are not open yet.',
        );
    });

    it('falls back when the body is not JSON', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response('<html>', { status: 502 }),
        );
        const err = await apiQuery('/quote').catch((e: unknown) => e);
        expect(queryErrorMessage(err, fallback)).toBe('fallback');
    });

    it('falls back when the request got no answer', () => {
        expect(queryErrorMessage(new TypeError('offline'), fallback)).toBe(
            'fallback',
        );
    });
});

describe('meta.invalidates', () => {
    it('invalidates the declared queries once a write succeeds', async () => {
        queryClient.setQueryData(qk.fanfare('brass'), { name: 'Brass' });
        queryClient.setQueryData(qk.fanfare('other'), { name: 'Other' });
        const write = new MutationObserver(queryClient, {
            mutationFn: async () => 'ok',
            meta: { invalidates: [qk.fanfare('brass')] },
        });
        await write.mutate();
        // The declared band is now stale; the other one is untouched.
        expect(
            queryClient.getQueryState(qk.fanfare('brass'))?.isInvalidated,
        ).toBe(true);
        expect(
            queryClient.getQueryState(qk.fanfare('other'))?.isInvalidated,
        ).toBe(false);
    });

    it('keeps the invalidation from a read sent before the write', async () => {
        queryClient.setQueryData(qk.fanfare('raced'), { name: 'Before' });
        // A read in flight when the write lands: its answer predates the write.
        void queryClient
            .fetchQuery({
                queryKey: qk.fanfare('raced'),
                queryFn: () =>
                    new Promise((resolve) =>
                        setTimeout(() => resolve({ name: 'Stale' }), 20),
                    ),
                staleTime: 0,
            })
            .catch(() => {});
        const write = new MutationObserver(queryClient, {
            mutationFn: async () => 'ok',
            meta: { invalidates: [qk.fanfare('raced')] },
        });
        await write.mutate();
        await new Promise((resolve) => setTimeout(resolve, 40));
        expect(
            queryClient.getQueryState(qk.fanfare('raced'))?.isInvalidated,
        ).toBe(true);
        expect(queryClient.getQueryData(qk.fanfare('raced'))).toEqual({
            name: 'Before',
        });
    });

    it('lets a first load finish when a write invalidates its key', async () => {
        // A page load waiting for a detail that was never cached: cancelling
        // it would fail the page.
        const load = queryClient.fetchQuery({
            queryKey: qk.fanfare('loading'),
            queryFn: () =>
                new Promise((resolve) =>
                    setTimeout(() => resolve({ name: 'Loaded' }), 20),
                ),
        });
        const write = new MutationObserver(queryClient, {
            mutationFn: async () => 'ok',
            meta: { invalidates: [qk.fanfare('loading')] },
        });
        await write.mutate();
        await expect(load).resolves.toEqual({ name: 'Loaded' });
    });

    it('leaves the cache alone when a write fails', async () => {
        queryClient.setQueryData(qk.fanfare('failed'), { name: 'Failed' });
        const write = new MutationObserver(queryClient, {
            mutationFn: async () => {
                throw new Error('refused');
            },
            meta: { invalidates: [qk.fanfare('failed')] },
        });
        await write.mutate().catch(() => {});
        expect(
            queryClient.getQueryState(qk.fanfare('failed'))?.isInvalidated,
        ).toBe(false);
    });
});

describe('ensureDetail', () => {
    const key = qk.event('brass', 'e1');
    const path = '/api/fanfare/brass/events/e1';

    it('waits for the network when nothing is cached', async () => {
        queryClient.removeQueries({ queryKey: key });
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(JSON.stringify({ name: 'Fresh' })),
        );
        expect(await ensureDetail(key, path)).toEqual({ name: 'Fresh' });
    });

    it('serves a stale copy at once and refreshes it in the background', async () => {
        queryClient.setQueryData(key, { name: 'Old' }, { updatedAt: 0 });
        // The refresh never answers: the call must not wait for it.
        vi.mocked(apiFetch).mockReturnValueOnce(new Promise(() => {}));
        expect(await ensureDetail(key, path)).toEqual({ name: 'Old' });
        expect(apiFetch).toHaveBeenLastCalledWith(path);
        await queryClient.cancelQueries({ queryKey: key });
    });

    it('rejects with the status when the server refuses an uncached detail', async () => {
        // The load tells a refusal (redirect) from an unreachable server (503)
        // by this error.
        queryClient.removeQueries({ queryKey: key });
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(null, { status: 404 }),
        );
        await expect(ensureDetail(key, path)).rejects.toEqual(
            new ApiError(404),
        );
    });

    it('waits for the server once a write invalidated the copy', async () => {
        // Back from the edit page: the edit must show, not the old copy.
        queryClient.setQueryData(key, { name: 'Before edit' });
        await queryClient.invalidateQueries({ queryKey: key });
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(JSON.stringify({ name: 'After edit' })),
        );
        expect(await ensureDetail(key, path)).toEqual({ name: 'After edit' });
    });

    it('does not refresh a copy that is still fresh', async () => {
        queryClient.setQueryData(key, { name: 'Recent' });
        vi.mocked(apiFetch).mockClear();
        expect(await ensureDetail(key, path)).toEqual({ name: 'Recent' });
        expect(apiFetch).not.toHaveBeenCalled();
    });
});

describe('fetchDetail offline', () => {
    const lost = () => {
        throw new TypeError('Failed to fetch');
    };

    it('hands over the copy the server sent in this session', async () => {
        const key = qk.expense('brass', 'off-1');
        queryClient.setQueryData(key, { amount: 54 }, { updatedAt: 0 });
        vi.mocked(apiFetch).mockImplementation(async () => lost());
        expect(
            await fetchDetail(key, '/api/fanfare/brass/expenses/off-1'),
        ).toEqual({ amount: 54 });
        vi.mocked(apiFetch).mockReset();
    });

    it('never hands over a copy restored from the device', async () => {
        const key = qk.expense('brass', 'off-2');
        queryClient.setQueryData(key, { amount: 54 }, { updatedAt: 0 });
        vi.mocked(apiFetch).mockImplementation(async () => lost());
        vi.mocked(restoredFromDevice).mockReturnValue(true);
        await expect(
            fetchDetail(key, '/api/fanfare/brass/expenses/off-2'),
        ).rejects.toBeInstanceOf(TypeError);
        vi.mocked(restoredFromDevice).mockReturnValue(false);
        vi.mocked(apiFetch).mockReset();
    });
});

describe('fetchDetail and a copy kept by an older version', () => {
    it('never fills a form from it', async () => {
        const key = qk.piece('brass', 'legacy-1');
        const path = '/api/fanfare/brass/pieces/legacy-1';
        vi.mocked(apiFetch).mockImplementationOnce(async () => {
            legacyServed.add(path);
            return new Response(JSON.stringify({ title: 'Old' }));
        });
        await expect(fetchDetail(key, path)).rejects.toBeInstanceOf(
            DeviceCopyError,
        );
        legacyServed.clear();
    });
});

describe('ensureDetail offline', () => {
    it('hands over an invalidated copy, even one restored from the device', async () => {
        // A read page: any copy beats the offline error.
        const key = qk.event('brass', 'off-3');
        queryClient.setQueryData(key, { name: 'Parade' });
        await queryClient.invalidateQueries({
            queryKey: key,
            refetchType: 'none',
        });
        vi.mocked(apiFetch).mockRejectedValue(new TypeError('Failed to fetch'));
        vi.mocked(restoredFromDevice).mockReturnValue(true);
        expect(
            await ensureDetail(key, '/api/fanfare/brass/events/off-3'),
        ).toEqual({ name: 'Parade' });
        vi.mocked(restoredFromDevice).mockReturnValue(false);
        vi.mocked(apiFetch).mockReset();
    });
});

describe('fetchFresh', () => {
    it('waits for the server over a copy restored from the device', async () => {
        // An edit page seeds its form from it once: an old copy would undo,
        // once saved, the changes made since.
        const queryKey = qk.expense('brass', 'fresh-1');
        queryClient.setQueryData(queryKey, { amount: 12 });
        vi.mocked(restoredFromDevice).mockReturnValueOnce(true);
        const data = await fetchFresh({
            queryKey,
            queryFn: async () => ({ amount: 54 }),
        });
        expect(data).toEqual({ amount: 54 });
    });

    it('answers with a fresh copy the server sent', async () => {
        const queryKey = qk.expense('brass', 'fresh-2');
        queryClient.setQueryData(queryKey, { amount: 12 });
        const queryFn = vi.fn(async () => ({ amount: 54 }));
        expect(await fetchFresh({ queryKey, queryFn })).toEqual({ amount: 12 });
        expect(queryFn).not.toHaveBeenCalled();
    });

    it('rejects rather than answer with the copy', async () => {
        const queryKey = qk.expense('brass', 'fresh-3');
        queryClient.setQueryData(queryKey, { amount: 12 });
        vi.mocked(restoredFromDevice).mockReturnValueOnce(true);
        await expect(
            fetchFresh({
                queryKey,
                queryFn: async () => {
                    throw new ApiError(404);
                },
            }),
        ).rejects.toEqual(new ApiError(404));
    });

    it('leaves the options of the query as they are', async () => {
        // Its later refreshes use them: they must still save the data.
        const queryKey = qk.expense('brass', 'fresh-4');
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(JSON.stringify({ amount: 54 })),
        );
        await fetchDetail(queryKey, '/api/fanfare/brass/expenses/fresh-4');
        const query = queryClient.getQueryCache().find({ queryKey });
        expect(query?.options.persister).toBe(persister.persisterFn);
        expect(query?.options.retry).toBe(retryQuery);
    });
});

describe('serverData', () => {
    const key = qk.instruments('brass');

    it('hands over what the server answered', () => {
        const query = { data: ['tuba'], isFetching: false, isError: false };
        expect(serverData(query, key)).toEqual(['tuba']);
    });

    it('waits while the data is a copy restored from the device', () => {
        vi.mocked(restoredFromDevice).mockReturnValue(true);
        const idle = { data: ['tuba'], isFetching: false, isError: false };
        const refreshing = { ...idle, isFetching: true };
        expect(serverData(idle, key)).toBeUndefined();
        expect(serverData(refreshing, key)).toBeUndefined();
        expect(restoredFromDevice).toHaveBeenCalledWith(hashKey(key));
        vi.mocked(restoredFromDevice).mockReturnValue(false);
    });

    it('never hands over the copy, even once the refresh failed', () => {
        vi.mocked(restoredFromDevice).mockReturnValue(true);
        const failed = { data: ['tuba'], isFetching: false, isError: true };
        expect(serverData(failed, key)).toBeUndefined();
        vi.mocked(restoredFromDevice).mockReturnValue(false);
    });
});

describe('serverDataFailed', () => {
    const key = qk.instruments('brass');
    const failed = { data: undefined, isFetching: false, isError: true };

    it('says so when the server could not be reached and nothing came', () => {
        expect(serverDataFailed(failed, key)).toBe(true);
    });

    it('says so when the only data is a copy restored from the device', () => {
        vi.mocked(restoredFromDevice).mockReturnValue(true);
        expect(serverDataFailed({ ...failed, data: ['tuba'] }, key)).toBe(true);
        vi.mocked(restoredFromDevice).mockReturnValue(false);
    });

    it('not while the request is retried', () => {
        expect(serverDataFailed({ ...failed, isFetching: true }, key)).toBe(
            false,
        );
    });

    it('not when a failed refresh left what the server answered before', () => {
        expect(serverDataFailed({ ...failed, data: ['tuba'] }, key)).toBe(
            false,
        );
    });
});

describe('startDetail', () => {
    const key = qk.event('brass', 'e2');
    const path = '/api/fanfare/brass/events/e2';

    it('starts loading an uncached detail without waiting for it', async () => {
        queryClient.removeQueries({ queryKey: key });
        let answer: (response: Response) => void = () => {};
        vi.mocked(apiFetch).mockReturnValueOnce(
            new Promise((resolve) => {
                answer = resolve;
            }),
        );
        startDetail(key, path);
        // After a look for a copy saved on the device.
        await vi.waitFor(() => expect(apiFetch).toHaveBeenLastCalledWith(path));
        expect(queryClient.getQueryData(key)).toBeUndefined();
        answer(new Response(JSON.stringify({ name: 'Fresh' })));
        await vi.waitFor(() =>
            expect(queryClient.getQueryData(key)).toEqual({ name: 'Fresh' }),
        );
    });

    it('keeps a stale copy while it refreshes it', async () => {
        queryClient.setQueryData(key, { name: 'Old' }, { updatedAt: 0 });
        vi.mocked(apiFetch).mockReturnValueOnce(new Promise(() => {}));
        startDetail(key, path);
        expect(apiFetch).toHaveBeenLastCalledWith(path);
        expect(queryClient.getQueryData(key)).toEqual({ name: 'Old' });
        await queryClient.cancelQueries({ queryKey: key });
    });

    it('drops a copy a write invalidated', async () => {
        // Back from the edit page: the old copy must not show.
        queryClient.setQueryData(key, { name: 'Before edit' });
        await queryClient.invalidateQueries({ queryKey: key });
        vi.mocked(apiFetch).mockReturnValueOnce(new Promise(() => {}));
        startDetail(key, path);
        expect(queryClient.getQueryData(key)).toBeUndefined();
        // Nor the copy on the device, which predates the write too.
        expect(forgetPersisted).toHaveBeenCalledWith(hashKey(key));
        await queryClient.cancelQueries({ queryKey: key });
    });

    it('does not refresh a copy that is still fresh', () => {
        queryClient.setQueryData(key, { name: 'Recent' });
        vi.mocked(apiFetch).mockClear();
        startDetail(key, path);
        expect(apiFetch).not.toHaveBeenCalled();
    });

    it('keeps a copy on screen while it refreshes it', async () => {
        // The network coming back invalidates every entry and reruns the
        // loads: the page shown must not turn into a skeleton.
        queryClient.setQueryData(key, { name: 'Shown' });
        const observer = new QueryObserver(queryClient, {
            queryKey: key,
            queryFn: () => new Promise(() => {}),
            enabled: false,
        });
        const unsubscribe = observer.subscribe(() => {});
        await queryClient.invalidateQueries({ queryKey: key });
        vi.mocked(apiFetch).mockReturnValueOnce(new Promise(() => {}));
        startDetail(key, path);
        expect(queryClient.getQueryData(key)).toEqual({ name: 'Shown' });
        unsubscribe();
        await queryClient.cancelQueries({ queryKey: key });
    });

    it('drops a copy a layout only reads', async () => {
        // Back from the edit page, the section layout still reads the entry
        // for the neighbours: the old copy must not show for that.
        queryClient.setQueryData(key, { name: 'Before edit' });
        const reader = new QueryObserver(queryClient, {
            queryKey: key,
            queryFn: skipToken,
        });
        const unsubscribe = reader.subscribe(() => {});
        await queryClient.invalidateQueries({ queryKey: key });
        vi.mocked(apiFetch).mockReturnValueOnce(new Promise(() => {}));
        startDetail(key, path);
        expect(queryClient.getQueryData(key)).toBeUndefined();
        unsubscribe();
        await queryClient.cancelQueries({ queryKey: key });
    });

    it('lets a swipe preview show a cached copy at once', async () => {
        // A copy older than staleTime is refreshed, but the preview does not
        // wait for it.
        queryClient.setQueryData(key, { name: 'Old' }, { updatedAt: 0 });
        vi.mocked(apiFetch).mockReturnValueOnce(new Promise(() => {}));
        expect(await loadDetail(key, path)).toBe(true);
        expect(apiFetch).toHaveBeenLastCalledWith(path);
        await queryClient.cancelQueries({ queryKey: key });
    });

    it('waits for the detail when asked, with no copy', async () => {
        // Going back: the scroll position needs the page, not a skeleton.
        queryClient.removeQueries({ queryKey: key });
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(JSON.stringify({ name: 'Back' })),
        );
        await startDetail(key, path, { wait: true });
        expect(queryClient.getQueryData(key)).toEqual({ name: 'Back' });
    });

    it('tells a swipe preview whether the detail loads', async () => {
        queryClient.removeQueries({ queryKey: key });
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(null, { status: 404 }),
        );
        expect(await loadDetail(key, path)).toBe(false);
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(JSON.stringify({ name: 'Next' })),
        );
        expect(await loadDetail(key, path)).toBe(true);
    });

    it('leaves a failure to the page', async () => {
        queryClient.removeQueries({ queryKey: key });
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(null, { status: 404 }),
        );
        startDetail(key, path);
        await vi.waitFor(() =>
            expect(queryClient.getQueryState(key)?.error).toEqual(
                new ApiError(404),
            ),
        );
    });
});

describe('notifyManager', () => {
    it('hands state to the screens before the next input event', async () => {
        const seen = vi.fn();
        notifyManager.batch(() => notifyManager.schedule(seen));
        await Promise.resolve();
        expect(seen).toHaveBeenCalledOnce();
    });
});

describe('followUp', () => {
    it('never fails the write it follows', async () => {
        await expect(
            followUp(Promise.reject(new Error('navigation failed'))),
        ).resolves.toBeUndefined();
    });
});

describe('coming back to the app', () => {
    // The app mounts the client through QueryClientProvider; that is what
    // subscribes it to the focus and online managers.
    beforeAll(() => queryClient.mount());
    afterAll(() => queryClient.unmount());

    /** Show a query on screen, with data fetched `age` ms ago. */
    function shown(key: string, age: number) {
        const queryFn = vi.fn(async () => ({ name: 'fresh' }));
        queryClient.setQueryData(
            qk.fanfare(key),
            { name: 'old' },
            {
                updatedAt: Date.now() - age,
            },
        );
        // Not on mount: only coming back may refetch here.
        const observer = new QueryObserver(queryClient, {
            queryKey: qk.fanfare(key),
            queryFn,
            refetchOnMount: false,
        });
        const unsubscribe = observer.subscribe(() => {});
        return { queryFn, unsubscribe };
    }

    /** Hide the app, then show it again. */
    function comeBack() {
        focusManager.setFocused(false);
        focusManager.setFocused(true);
        focusManager.setFocused(undefined);
    }

    it('refreshes a screen whose data is older than staleTime', async () => {
        const screen = shown('stale-on-screen', 60_000);
        comeBack();
        await vi.waitFor(() => expect(screen.queryFn).toHaveBeenCalledOnce());
        screen.unsubscribe();
    });

    it('leaves fresh data alone', async () => {
        const fresh = shown('fresh-on-screen', 1_000);
        // The control: a stale screen next to it, refetched by the same return.
        const stale = shown('stale-next-to-it', 60_000);
        comeBack();
        await vi.waitFor(() => expect(stale.queryFn).toHaveBeenCalledOnce());
        expect(fresh.queryFn).not.toHaveBeenCalled();
        fresh.unsubscribe();
        stale.unsubscribe();
    });
});

describe('warmQuery', () => {
    it('asks the server even over a fresh copy, then saves the answer', async () => {
        const queryKey = qk.piece('brass', 'warm-1');
        queryClient.setQueryData(queryKey, { title: 'Old' });
        const save = vi.spyOn(persister, 'persistQueryByKey');
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(JSON.stringify({ title: 'New' })),
        );
        await warmQuery({
            queryKey,
            queryFn: () => apiQuery('/api/fanfare/brass/pieces/warm-1'),
        });
        expect(queryClient.getQueryData(queryKey)).toEqual({ title: 'New' });
        expect(save).toHaveBeenCalledWith(queryKey, queryClient);
        save.mockRestore();
    });

    it('saves nothing when the server cannot be reached', async () => {
        const queryKey = qk.piece('brass', 'warm-2');
        const save = vi.spyOn(persister, 'persistQueryByKey');
        await expect(
            warmQuery({
                queryKey,
                queryFn: async () => {
                    throw new ApiError(404);
                },
            }),
        ).rejects.toThrow();
        expect(save).not.toHaveBeenCalled();
        save.mockRestore();
    });
});

describe('fetchServerFirst', () => {
    it('asks the server over any copy, then saves the answer', async () => {
        const queryKey = qk.shareLink('e', 'first-1');
        queryClient.setQueryData(queryKey, { path: '/old' });
        const retrieve = vi.spyOn(persister, 'retrieveQuery');
        const save = vi.spyOn(persister, 'persistQueryByKey');

        const data = await fetchServerFirst({
            queryKey,
            queryFn: async () => ({ path: '/new' }),
        });

        expect(data).toEqual({ path: '/new' });
        expect(queryClient.getQueryData(queryKey)).toEqual({ path: '/new' });
        expect(retrieve).not.toHaveBeenCalled();
        expect(save).toHaveBeenCalledWith(queryKey, queryClient);
        retrieve.mockRestore();
        save.mockRestore();
    });

    it('leaves the options of the query as they were', async () => {
        const queryKey = qk.shareLink('e', 'first-2');
        queryClient.setQueryData(queryKey, { path: '/old' });

        await fetchServerFirst({
            queryKey,
            queryFn: async () => ({ path: '/new' }),
        });

        const query = queryClient.getQueryCache().find({ queryKey });
        expect(query?.options.persister).toBe(persister.persisterFn);
        expect(query?.options.retry).toBe(retryQuery);
    });

    it('reads the data in memory when the server cannot be reached', async () => {
        const queryKey = qk.shareLink('e', 'first-3');
        queryClient.setQueryData(queryKey, { path: '/memory' });

        const data = await fetchServerFirst({
            queryKey,
            queryFn: async (): Promise<{ path: string }> => {
                throw new TypeError('Failed to fetch');
            },
        });

        expect(data).toEqual({ path: '/memory' });
    });

    it('reads the copy saved on the device when nothing is in memory', async () => {
        const retrieve = vi
            .spyOn(persister, 'retrieveQuery')
            .mockResolvedValueOnce({ path: '/saved' });

        const data = await fetchServerFirst({
            queryKey: qk.shareLink('e', 'first-4'),
            queryFn: async (): Promise<{ path: string }> => {
                throw new TypeError('Failed to fetch');
            },
        });

        expect(data).toEqual({ path: '/saved' });
        expect(retrieve).toHaveBeenCalledWith(
            hashKey(qk.shareLink('e', 'first-4')),
        );
        retrieve.mockRestore();
    });

    it('fails when the server cannot be reached and nothing is saved', async () => {
        const retrieve = vi
            .spyOn(persister, 'retrieveQuery')
            .mockResolvedValueOnce(undefined);

        await expect(
            fetchServerFirst({
                queryKey: qk.shareLink('e', 'first-5'),
                queryFn: async (): Promise<{ path: string }> => {
                    throw new TypeError('Failed to fetch');
                },
            }),
        ).rejects.toBeInstanceOf(TypeError);
        retrieve.mockRestore();
    });

    it('never reads a copy when the server refuses', async () => {
        const queryKey = qk.shareLink('e', 'first-6');
        queryClient.setQueryData(queryKey, { path: '/memory' });
        const retrieve = vi.spyOn(persister, 'retrieveQuery');

        await expect(
            fetchServerFirst({
                queryKey,
                queryFn: async (): Promise<{ path: string }> => {
                    throw new ApiError(404);
                },
            }),
        ).rejects.toBeInstanceOf(ApiError);
        expect(retrieve).not.toHaveBeenCalled();
        retrieve.mockRestore();
    });
});
