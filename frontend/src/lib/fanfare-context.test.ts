import type { PersistedQuery } from '@tanstack/query-persist-client-core';
import { hashKey } from '@tanstack/svelte-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '#lib/api.ts';
import { forgetPersisted, restoredFromDevice } from '#lib/offline/persister.ts';
import { invalidate } from '$app/navigation';
import {
    fanfareContextDep,
    loadBand,
    loadFanfareContext,
    prefetchFanfareContexts,
} from './fanfare-context';
import { ApiError, persister, qk, queryClient } from './query';

vi.mock('$app/navigation', () => ({ invalidate: vi.fn(async () => {}) }));
vi.mock('#lib/api.ts', () => ({ apiFetch: vi.fn() }));
vi.mock('#lib/offline/persister.ts', async (importOriginal) => {
    const actual =
        await importOriginal<typeof import('#lib/offline/persister.ts')>();
    return {
        ...actual,
        forgetPersisted: vi.fn(async () => {}),
        restoredFromDevice: vi.fn(actual.restoredFromDevice),
    };
});

const SLUG = 'brass';

/** A server answer for the band, with the given name. */
function answer(name: string): Response {
    return new Response(
        JSON.stringify({
            fanfare: { slug: SLUG, name },
            musician: { id: 'm1' },
            instruments: [],
        }),
    );
}

/** The name in the cached context, if any. */
function cachedName(): string | undefined {
    return queryClient.getQueryData<{ fanfare: { name: string } }>(
        qk.fanfare(SLUG),
    )?.fanfare.name;
}

/** Let the background check settle. */
async function settle(): Promise<void> {
    await vi.waitFor(() =>
        expect(queryClient.isFetching({ queryKey: qk.fanfare(SLUG) })).toBe(0),
    );
    await new Promise((resolve) => setTimeout(resolve));
}

/** Have the device hold a context saved three days ago, named `name`. */
function saveOnDevice(name: string): number {
    const dataUpdatedAt = Date.now() - 3 * 86_400_000;
    const entry = {
        state: {
            data: {
                fanfare: { slug: SLUG, name },
                musician: {},
                instruments: [],
            },
            dataUpdatedAt,
        },
    } as unknown as PersistedQuery;
    vi.spyOn(persister, 'retrieveQuery').mockImplementationOnce(
        async (_hash, afterRestore) => {
            setTimeout(() => afterRestore?.(entry));
            return entry.state.data;
        },
    );
    return dataUpdatedAt;
}

/** Put a context in the cache, as a first visit would. */
async function visit(name: string): Promise<void> {
    vi.mocked(apiFetch).mockResolvedValueOnce(answer(name));
    await loadFanfareContext(SLUG, false);
}

beforeEach(() => {
    queryClient.clear();
    vi.mocked(apiFetch).mockReset();
    vi.mocked(invalidate).mockClear();
});

afterEach(async () => {
    await settle();
});

describe('loadFanfareContext', () => {
    it('waits for the server on the first visit to a band', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(answer('Brass'));
        const context = await loadFanfareContext(SLUG, false);
        expect(context.fanfare.name).toBe('Brass');
        expect(apiFetch).toHaveBeenCalledWith(`/api/fanfare/${SLUG}`);
    });

    it('moves to another page with the cached context', async () => {
        await visit('Brass');
        // The answer never comes: the navigation must not wait for it.
        vi.mocked(apiFetch).mockReturnValueOnce(new Promise(() => {}));
        const context = await loadFanfareContext(SLUG, false);
        expect(context.fanfare.name).toBe('Brass');
        expect(apiFetch).toHaveBeenCalledTimes(2);
        await queryClient.cancelQueries();
    });

    it('leaves the page alone when the background check finds no change', async () => {
        await visit('Brass');
        vi.mocked(apiFetch).mockResolvedValueOnce(answer('Brass'));
        await loadFanfareContext(SLUG, false);
        await settle();
        expect(invalidate).not.toHaveBeenCalled();
    });

    it('reruns the load of that band when the background check finds a change', async () => {
        await visit('Brass');
        vi.mocked(apiFetch).mockResolvedValueOnce(answer('Renamed'));
        await loadFanfareContext(SLUG, false);
        await settle();
        // `true` keeps `page.state`, so an open sheet stays open.
        expect(invalidate).toHaveBeenCalledWith(fanfareContextDep(SLUG), true);
        expect(cachedName()).toBe('Renamed');
    });

    it('waits for the server on a refresh', async () => {
        await visit('Brass');
        vi.mocked(apiFetch).mockResolvedValueOnce(answer('Renamed'));
        const context = await loadFanfareContext(SLUG, true);
        expect(context.fanfare.name).toBe('Renamed');
    });

    it('waits for the server once the cached context was invalidated', async () => {
        // What a settings page does after a write.
        await visit('Brass');
        await queryClient.invalidateQueries();
        vi.mocked(apiFetch).mockResolvedValueOnce(answer('Renamed'));
        const context = await loadFanfareContext(SLUG, false);
        expect(context.fanfare.name).toBe('Renamed');
    });

    it('reports a server error on a refresh and forgets the band', async () => {
        await visit('Brass');
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(null, { status: 404 }),
        );
        await expect(loadFanfareContext(SLUG, true)).rejects.toBeInstanceOf(
            ApiError,
        );
        expect(cachedName()).toBeUndefined();
    });

    it('serves the copy in memory when a refresh cannot reach the server', async () => {
        await visit('Brass');
        vi.mocked(apiFetch).mockRejectedValueOnce(
            new TypeError('Failed to fetch'),
        );
        const context = await loadFanfareContext(SLUG, true);
        expect(context.fanfare.name).toBe('Brass');
    });

    it('reruns the load when access is lost in the background', async () => {
        await visit('Brass');
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(null, { status: 403 }),
        );
        await loadFanfareContext(SLUG, false);
        await settle();
        expect(cachedName()).toBeUndefined();
        // `true` keeps `page.state`, so an open sheet stays open.
        expect(invalidate).toHaveBeenCalledWith(fanfareContextDep(SLUG), true);
    });

    it('keeps the cached context through a server fault in the background', async () => {
        await visit('Brass');
        vi.mocked(apiFetch).mockResolvedValueOnce(
            Response.json({ detail: 'Internal error' }, { status: 500 }),
        );
        await loadFanfareContext(SLUG, false);
        await settle();
        expect(invalidate).not.toHaveBeenCalled();
        expect(cachedName()).toBe('Brass');
    });

    it('keeps the cached context when the background check cannot reach the server', async () => {
        // Also what apiFetch throws while a deploy restarts the server: not a
        // reason to leave the page.
        await visit('Brass');
        vi.mocked(apiFetch).mockRejectedValueOnce(
            new TypeError('Failed to fetch'),
        );
        await loadFanfareContext(SLUG, false);
        await settle();
        expect(invalidate).not.toHaveBeenCalled();
        expect(cachedName()).toBe('Brass');
    });

    it('asks again when a write cancels the read in flight', async () => {
        let answerFirst: (r: Response) => void = () => {};
        vi.mocked(apiFetch)
            .mockReturnValueOnce(
                new Promise((resolve) => {
                    answerFirst = resolve;
                }),
            )
            .mockResolvedValueOnce(answer('After'));
        const loading = loadFanfareContext(SLUG, false);
        await vi.waitFor(() => expect(apiFetch).toHaveBeenCalledTimes(1));
        await queryClient.cancelQueries({ queryKey: qk.fanfare(SLUG) });
        answerFirst(answer('Before'));
        const context = await loading;
        expect(context.fanfare.name).toBe('After');
    });

    it('starts with the copy saved on the device, with its age', async () => {
        const savedAt = saveOnDevice('Saved');
        // The answer never comes: the start must not wait for it.
        vi.mocked(apiFetch).mockReturnValueOnce(new Promise(() => {}));
        const context = await loadFanfareContext(SLUG, false);
        expect(context.fanfare.name).toBe('Saved');
        expect(queryClient.getQueryState(qk.fanfare(SLUG))?.dataUpdatedAt).toBe(
            savedAt,
        );
        await queryClient.cancelQueries();
    });

    it('reruns the load when the saved copy was out of date', async () => {
        // Read once by the layout, the copy is checked like one in memory.
        saveOnDevice('Saved');
        vi.mocked(apiFetch).mockResolvedValueOnce(answer('Brass'));
        await loadFanfareContext(SLUG, false);
        await settle();
        expect(cachedName()).toBe('Brass');
        expect(invalidate).toHaveBeenCalledWith(fanfareContextDep(SLUG), true);
    });

    it('waits for the server on a refresh, and keeps saving the context', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(answer('Brass'));
        const context = await loadFanfareContext(SLUG, true);
        expect(context.fanfare.name).toBe('Brass');
        const query = queryClient.getQueryCache().find({
            queryKey: qk.fanfare(SLUG),
        });
        expect(query?.options.persister).toBe(persister.persisterFn);
    });

    it('keeps the copy in memory on a refresh the server misses', async () => {
        // The network coming back reruns the layout: a flicker must not
        // replace the band with the offline error.
        await visit('Cached');
        vi.mocked(apiFetch).mockRejectedValueOnce(
            new TypeError('Failed to fetch'),
        );
        const context = await loadFanfareContext(SLUG, true);
        expect(context.fanfare.name).toBe('Cached');
    });

    it('hands a form the copy the server sent in this session when missed', async () => {
        await visit('Cached');
        vi.mocked(apiFetch).mockRejectedValueOnce(
            new TypeError('Failed to fetch'),
        );
        const context = await loadFanfareContext(SLUG, true, true);
        expect(context.fanfare.name).toBe('Cached');
    });

    it('never hands a form a copy the persister restored when missed', async () => {
        queryClient.setQueryData(qk.fanfare(SLUG), {
            fanfare: { slug: SLUG, name: 'Restored' },
            musician: {},
            instruments: [],
        });
        vi.mocked(restoredFromDevice).mockReturnValue(true);
        vi.mocked(apiFetch).mockRejectedValue(new TypeError('Failed to fetch'));
        await expect(
            loadFanfareContext(SLUG, true, true),
        ).rejects.toBeInstanceOf(TypeError);
        // Back to the real mark.
        vi.mocked(restoredFromDevice).mockReset();
    });

    it('never hands a form the copy saved on the device when missed', async () => {
        // The form would send the old values back.
        saveOnDevice('Saved');
        vi.mocked(apiFetch).mockRejectedValueOnce(
            new TypeError('Failed to fetch'),
        );
        await loadFanfareContext(SLUG, false);
        await settle();
        expect(cachedName()).toBe('Saved');
        vi.mocked(apiFetch).mockRejectedValueOnce(
            new TypeError('Failed to fetch'),
        );
        await expect(
            loadFanfareContext(SLUG, true, true),
        ).rejects.toBeInstanceOf(TypeError);
    });

    it('forgets the saved copy once access is lost', async () => {
        await visit('Brass');
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(null, { status: 403 }),
        );
        await loadFanfareContext(SLUG, false);
        await settle();
        expect(forgetPersisted).toHaveBeenCalledWith(hashKey(qk.fanfare(SLUG)));
    });

    it('reports an unreachable server on the first visit', async () => {
        vi.mocked(apiFetch).mockRejectedValueOnce(
            new TypeError('Failed to fetch'),
        );
        await expect(loadFanfareContext(SLUG, false)).rejects.toBeInstanceOf(
            TypeError,
        );
    });
});

describe('loadBand', () => {
    it('sends the user home when the server refuses the band', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(null, { status: 403 }),
        );
        await expect(loadBand(SLUG, true)).rejects.toMatchObject({
            status: 302,
            location: '/fanfare/all/activity',
        });
    });

    it('shows the offline error when the server cannot be reached', async () => {
        vi.mocked(apiFetch).mockRejectedValueOnce(
            new TypeError('Failed to fetch'),
        );
        await expect(loadBand(SLUG, true)).rejects.toMatchObject({
            status: 503,
            body: { message: 'offline' },
        });
    });
});

describe('prefetchFanfareContexts', () => {
    it('loads the context of a band not yet cached', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(answer('Brass'));
        prefetchFanfareContexts([SLUG]);
        await settle();
        expect(cachedName()).toBe('Brass');
    });

    it('leaves a cached context alone', async () => {
        await visit('Cached');
        await settle();
        vi.mocked(apiFetch).mockClear();
        prefetchFanfareContexts([SLUG]);
        expect(apiFetch).not.toHaveBeenCalled();
    });

    it('lets the first visit wait for the request in flight', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(answer('Brass'));
        prefetchFanfareContexts([SLUG]);
        const context = await loadFanfareContext(SLUG, false);
        expect(context.fanfare.name).toBe('Brass');
        expect(apiFetch).toHaveBeenCalledTimes(1);
    });

    it('leaves a failure to the load of the band', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(null, { status: 403 }),
        );
        prefetchFanfareContexts([SLUG]);
        await settle();
        vi.mocked(apiFetch).mockResolvedValueOnce(answer('Joined'));
        const context = await loadFanfareContext(SLUG, false);
        expect(context.fanfare.name).toBe('Joined');
    });
});
