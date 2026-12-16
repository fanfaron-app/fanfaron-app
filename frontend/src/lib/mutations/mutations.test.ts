import { MutationObserver } from '@tanstack/svelte-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '#lib/api.ts';
import { WriteError } from '#lib/errors.ts';
import {
    createAnnouncementOptions,
    deleteAnnouncementOptions,
    updateAnnouncementOptions,
} from '#lib/mutations/announcements.ts';
import {
    attendanceOptions,
    NoAnswerError,
    quickAttendanceOptions,
    retryDetail,
    showAnswerAtOnce,
} from '#lib/mutations/attendance.ts';
import { updateBandOptions } from '#lib/mutations/band.ts';
import {
    createExpenseOptions,
    deleteExpenseOptions,
    reimburseOptions,
} from '#lib/mutations/expenses.ts';
import { updateMusicianOptions } from '#lib/mutations/musicians.ts';
import {
    thenNext,
    writeDelete,
    writeForm,
    writeJson,
} from '#lib/mutations/write.ts';
import { qk, queryClient } from '#lib/query.ts';
import { badges } from '#lib/stores/badges.ts';
import { apiUpload } from '#lib/upload.ts';

vi.mock('#lib/api.ts', () => ({ apiFetch: vi.fn() }));
vi.mock('#lib/upload.ts', () => ({ apiUpload: vi.fn() }));
vi.mock('#lib/stores/badges.ts', () => ({ badges: { refresh: vi.fn() } }));

/** Answer the next request with a JSON body and a status. */
function answer(body: unknown, status = 200): void {
    vi.mocked(apiFetch).mockResolvedValueOnce(
        new Response(body === undefined ? null : JSON.stringify(body), {
            status,
        }),
    );
}

/** The path, method and body of the last request. */
function sent() {
    const [path, init] = vi.mocked(apiFetch).mock.lastCall ?? [];
    return {
        path,
        method: init?.method,
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
    };
}

beforeEach(() => {
    vi.mocked(apiFetch).mockReset();
});

describe('writeJson', () => {
    it('sends the body as JSON and returns the answer', async () => {
        answer({ id: 'a' });
        expect(await writeJson('PATCH', '/api/x', { name: 'b' })).toEqual({
            id: 'a',
        });
        expect(sent()).toEqual({
            path: '/api/x',
            method: 'PATCH',
            body: { name: 'b' },
        });
    });

    it('sends no body when there is none', async () => {
        answer(undefined, 204);
        expect(await writeJson('DELETE', '/api/x')).toBeUndefined();
        const init = vi.mocked(apiFetch).mock.lastCall?.[1];
        expect(init).toEqual({ method: 'DELETE' });
    });

    it('returns nothing for an empty answer', async () => {
        answer(undefined, 200);
        expect(await writeJson('POST', '/api/x')).toBeUndefined();
    });

    it('rejects an answer that is not JSON', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(new Response('<html>'));
        await expect(writeJson('POST', '/api/x')).rejects.toThrow();
    });

    it('rejects a refusal with its body', async () => {
        answer({ code: 'last_board_member' }, 409);
        const refusal = writeJson('PATCH', '/api/x', {});
        await expect(refusal).rejects.toBeInstanceOf(WriteError);
        await expect(refusal).rejects.toMatchObject({
            body: { code: 'last_board_member' },
            status: 409,
        });
    });
});

describe('writeDelete', () => {
    it('counts something already gone as deleted', async () => {
        answer({ code: 'not_found' }, 404);
        await expect(writeDelete('/api/x')).resolves.toBeUndefined();
        answer({ code: 'last_board_member' }, 409);
        await expect(writeDelete('/api/x')).rejects.toMatchObject({
            status: 409,
        });
    });
});

describe('writeForm', () => {
    it('sends the form and returns the answer, or rejects a refusal', async () => {
        const form = new FormData();
        vi.mocked(apiUpload).mockResolvedValueOnce(
            new Response(JSON.stringify({ id: 'p1' })),
        );
        expect(await writeForm('/api/pieces', form)).toEqual({ id: 'p1' });
        expect(vi.mocked(apiUpload).mock.lastCall?.[1]).toBe(form);
        vi.mocked(apiUpload).mockResolvedValueOnce(
            new Response(null, { status: 413 }),
        );
        await expect(writeForm('/api/pieces', form)).rejects.toMatchObject({
            status: 413,
        });
    });
});

describe('mutation options', () => {
    it('answer for the signed-in musician, retried on a server fault', async () => {
        const options = attendanceOptions('brass', 'e1');
        answer(undefined, 204);
        await options.mutationFn?.({ status: 'PRESENT' }, {} as never);
        expect(sent()).toEqual({
            path: '/api/fanfare/brass/events/e1/attendance',
            method: 'PUT',
            body: { status: 'PRESENT' },
        });
        expect(options.scope).toEqual({ id: 'attendance-e1' });
        const retry = options.retry as (count: number, error: Error) => boolean;
        expect(retry(0, new WriteError(null, 503))).toBe(true);
        expect(retry(0, new WriteError(null, 409))).toBe(false);
        expect(retry(0, new TypeError('offline'))).toBe(true);
    });

    it("change a membership, or one's own", async () => {
        answer({ id: 'm1' });
        await updateMusicianOptions('brass', 'me').mutationFn?.(
            { role: 'GUEST' },
            {} as never,
        );
        expect(sent().path).toBe('/api/fanfare/brass/musicians/me');
    });

    it('change the band and refresh its context', async () => {
        const options = updateBandOptions('brass');
        answer({ name: 'Brass' });
        await options.mutationFn?.({ name: 'Brass' }, {} as never);
        expect(sent().path).toBe('/api/fanfare/brass/settings');
        expect(options.meta?.invalidates).toEqual([qk.fanfare('brass')]);
        expect(options.scope).toEqual({ id: 'band-settings-brass' });
    });

    it('process claims, then refresh the badges and move on', async () => {
        answer(undefined, 204);
        const then = vi.fn(async () => {});
        const reimburse = reimburseOptions('brass', then);
        await reimburse.mutationFn?.(
            [{ id: 'x1', reimbursed_amount: 1250 }],
            {} as never,
        );
        expect(sent()).toEqual({
            path: '/api/fanfare/brass/expenses/reimburse',
            method: 'POST',
            body: { items: [{ id: 'x1', reimbursed_amount: 1250 }] },
        });
        expect(reimburse.meta?.invalidates).toEqual([
            ['expenses'],
            ['expense'],
            ['activity'],
        ]);
        await (reimburse.onSuccess as (answer: undefined) => Promise<void>)(
            undefined,
        );
        expect(badges.refresh).toHaveBeenCalledOnce();
        expect(then).toHaveBeenCalledOnce();
    });

    it('send a claim form and drop the progress bar once it is sent', async () => {
        const upload = { start: vi.fn(), report: vi.fn(), reset: vi.fn() };
        vi.mocked(apiUpload).mockResolvedValueOnce(
            new Response(JSON.stringify({ id: 'x2' })),
        );
        const created = await createExpenseOptions(
            'brass',
            upload as never,
            async () => {},
        ).mutationFn?.(new FormData(), {} as never);
        expect(created).toEqual({ id: 'x2' });
        expect(vi.mocked(apiUpload).mock.lastCall?.[0]).toBe(
            '/api/fanfare/brass/expenses',
        );
        expect(upload.reset).toHaveBeenCalledOnce();
        answer(undefined, 204);
        await deleteExpenseOptions('brass', 'x2', async () => {}).mutationFn?.(
            undefined,
            {} as never,
        );
        expect(sent()).toMatchObject({
            path: '/api/fanfare/brass/expenses/x2',
            method: 'DELETE',
        });
    });

    it('post and delete announcements, and refresh their lists', async () => {
        const upload = { start: vi.fn(), report: vi.fn(), reset: vi.fn() };
        vi.mocked(apiUpload).mockResolvedValueOnce(new Response(null));
        const create = createAnnouncementOptions(
            'brass',
            upload as never,
            async () => {},
        );
        await create.mutationFn?.(new FormData(), {} as never);
        expect(vi.mocked(apiUpload).mock.lastCall?.[0]).toBe(
            '/api/fanfare/brass/announcements',
        );
        expect(upload.reset).toHaveBeenCalledOnce();
        expect(create.meta?.invalidates).toEqual([
            ['announcements'],
            ['announcement'],
        ]);
        answer(undefined, 204);
        await deleteAnnouncementOptions(
            'brass',
            'a1',
            async () => {},
        ).mutationFn?.(undefined, {} as never);
        expect(sent()).toMatchObject({
            path: '/api/fanfare/brass/announcements/a1',
            method: 'DELETE',
        });
    });

    it('change an announcement with a PATCH to its own path', async () => {
        const upload = { start: vi.fn(), report: vi.fn(), reset: vi.fn() };
        vi.mocked(apiUpload).mockResolvedValueOnce(new Response(null));
        await updateAnnouncementOptions(
            'brass',
            'a1',
            upload as never,
            async () => {},
        ).mutationFn?.(new FormData(), {} as never);
        const [path, , options] = vi.mocked(apiUpload).mock.lastCall ?? [];
        expect(path).toBe('/api/fanfare/brass/announcements/a1');
        expect(options).toMatchObject({ method: 'PATCH' });
    });
});

describe('thenNext', () => {
    it('runs the next step without failing the write', async () => {
        const next = thenNext([['x']], async () => {
            throw new Error('navigation failed');
        });
        await expect(next.onSuccess(undefined)).resolves.toBeUndefined();
        expect(next.meta.invalidates).toEqual([['x']]);
    });
});

describe('quickAttendanceOptions', () => {
    it('keeps a list read before the answer from putting the old status back', async () => {
        const key = ['events', 'brass', null];
        queryClient.setQueryData(key, { status: 'old' });
        const read = queryClient
            .fetchQuery({
                queryKey: key,
                queryFn: () =>
                    new Promise((resolve) =>
                        setTimeout(() => resolve({ status: 'stale read' }), 20),
                    ),
                staleTime: 0,
            })
            .catch(() => {});
        let shown: string | null = 'ABSENT';
        const options = quickAttendanceOptions(
            'brass',
            'e1',
            () => shown,
            (status) => {
                shown = status;
            },
        );
        const onMutate = options.onMutate as unknown as (answer: {
            status: string;
        }) => Promise<{ interrupted: unknown[] }>;
        const context = await onMutate({ status: 'PRESENT' });
        await read;
        expect(shown).toBe('PRESENT');
        expect(queryClient.getQueryData(key)).toEqual({ status: 'old' });
        expect(context.interrupted).toEqual([key]);
        // Once the answer is settled, the interrupted read runs again.
        (options.onSettled as (...args: unknown[]) => void)(
            undefined,
            null,
            { status: 'PRESENT' },
            context,
        );
        expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true);
    });
});

describe('showAnswerAtOnce', () => {
    it('reads an attendance table again when an answer cut its read short', async () => {
        const key = ['matrix', 'brass', { filter: 'upcoming' }];
        queryClient.setQueryData(key, { cell: 'old' });
        const read = queryClient
            .fetchQuery({
                queryKey: key,
                queryFn: () =>
                    new Promise((resolve) =>
                        setTimeout(() => resolve({ cell: 'stale read' }), 20),
                    ),
                staleTime: 0,
            })
            .catch(() => {});
        let shown: string | null = 'NOT_ANSWERED';
        const options = showAnswerAtOnce<unknown, { status: string }>(
            () => shown,
            (status) => {
                shown = status;
            },
            () => 'failed',
        );
        const context = await options.onMutate({ status: 'PRESENT' });
        await read;
        expect(shown).toBe('PRESENT');
        expect(queryClient.getQueryData(key)).toEqual({ cell: 'old' });
        options.onSettled(undefined, null, { status: 'PRESENT' }, context);
        expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true);
    });

    it('reads a list again when its first read is still on its way', async () => {
        const key = ['events', 'brass', { filter: 'upcoming', first: true }];
        let land: (value: unknown) => void = () => {};
        const read = queryClient
            .fetchQuery({
                queryKey: key,
                queryFn: () => new Promise((resolve) => (land = resolve)),
            })
            .catch(() => {});
        const options = showAnswerAtOnce<unknown, { status: string }>(
            () => null,
            () => {},
            () => 'failed',
        );
        const context = await options.onMutate({ status: 'PRESENT' });
        options.onSettled(undefined, null, { status: 'PRESENT' }, context);
        land({ pages: [] });
        await read;
        await vi.waitFor(() =>
            expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true),
        );
    });

    it('shows the previous answer again when the server refuses the new one', () => {
        let shown: string | null = 'MAYBE';
        const options = showAnswerAtOnce<unknown, { status: string }>(
            () => shown,
            (status) => {
                shown = status;
            },
            () => 'failed',
        );
        options.onError(
            new Error('refused'),
            { status: 'MAYBE' },
            { previous: 'ABSENT', interrupted: [], seen: new Map() },
        );
        expect(shown).toBe('ABSENT');
    });

    it('keeps a later answer on screen when an earlier one is refused', () => {
        let shown: string | null = 'MAYBE';
        const options = showAnswerAtOnce<unknown, { status: string }>(
            () => shown,
            (status) => {
                shown = status;
            },
            () => 'failed',
        );
        options.onError(
            new Error('refused'),
            { status: 'PRESENT' },
            { previous: null, interrupted: [], seen: new Map() },
        );
        expect(shown).toBe('MAYBE');
    });

    it('reads a table again only once every answer has reached the server', async () => {
        const key = ['matrix', 'brass', { filter: 'past' }];
        queryClient.setQueryData(key, { cell: 'old' });
        // Two answers, each saved when the test says so. Each one changes
        // the table as it shows.
        const saves: (() => void)[] = [];
        const send = (status: string) =>
            new MutationObserver(queryClient, {
                mutationFn: () =>
                    new Promise<void>((resolve) => saves.push(resolve)),
                ...showAnswerAtOnce<void, { status: string }>(
                    () => null,
                    () =>
                        queryClient.setQueryData(key, {
                            cell: status,
                        }),
                    () => 'failed',
                ),
            }).mutate({ status });
        const first = send('PRESENT');
        const second = send('MAYBE');
        await vi.waitFor(() => expect(saves).toHaveLength(2));
        saves[0]();
        await first;
        expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false);
        saves[1]();
        await second;
        expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true);
    });

    it('waits for a second answer to the same cell before reading again', async () => {
        const key = ['matrix', 'brass', { filter: 'upcoming', queued: true }];
        queryClient.setQueryData(key, { cell: 'old' });
        const saves: (() => void)[] = [];
        // One scope: the second answer waits behind the first, paused.
        const send = (status: string) =>
            new MutationObserver(queryClient, {
                scope: { id: 'one-cell' },
                mutationFn: () =>
                    new Promise<void>((resolve) => saves.push(resolve)),
                ...showAnswerAtOnce<void, { status: string }>(
                    () => null,
                    () => queryClient.setQueryData(key, { cell: status }),
                    () => 'failed',
                ),
            }).mutate({ status });
        const first = send('PRESENT');
        const second = send('MAYBE');
        await vi.waitFor(() => expect(saves).toHaveLength(1));
        saves[0]();
        await first;
        expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false);
        await vi.waitFor(() => expect(saves).toHaveLength(2));
        saves[1]();
        await second;
        expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true);
    });

    it('does not read a table again after a single answer', async () => {
        const key = ['matrix', 'brass', { filter: 'upcoming', alone: true }];
        queryClient.setQueryData(key, { cell: 'old' });
        const options = showAnswerAtOnce<unknown, { status: string }>(
            () => null,
            () => queryClient.setQueryData(key, { cell: 'new' }),
            () => 'failed',
        );
        const context = await options.onMutate({ status: 'PRESENT' });
        options.onSettled(undefined, null, { status: 'PRESENT' }, context);
        expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false);
    });
});

describe('retryDetail', () => {
    it('never retries a detail left without an answer', () => {
        expect(retryDetail(0, new NoAnswerError())).toBe(false);
    });

    it('retries a network failure as other writes do', () => {
        expect(retryDetail(0, new TypeError('Failed to fetch'))).toBe(true);
    });
});
