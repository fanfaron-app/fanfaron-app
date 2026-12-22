import {
    hashKey,
    type Mutation,
    type MutationStatus,
    mutationOptions,
    onlineManager,
    type QueryKey,
} from '@tanstack/svelte-query';
import { writeErrorMessage } from '#lib/errors.ts';
import { writeJson } from '#lib/mutations/write.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    family,
    idempotentRetry,
    queryClient,
    retryQuery,
} from '#lib/query.ts';
import { badges } from '#lib/stores/badges.ts';
import { toaster } from '#lib/toast.ts';

/** A musician's answer for an event. A field left out is not sent. */
export interface AttendanceAnswer {
    status: string;
    alternate_instrument_id?: string | null;
    comment?: string | null;
}

/**
 * The signed-in musician answers for an event.
 *
 * Musicians answer at concerts, where the network is often bad. The PUT sets
 * the answer, so sending it again is safe: it is retried. `scope` sends the
 * answers to one event one at a time.
 */
export function attendanceOptions(slug: string, eventId: string) {
    return mutationOptions({
        ...idempotentRetry,
        scope: { id: `attendance-${eventId}` },
        mutationFn: (answer: AttendanceAnswer) =>
            writeJson(
                'PUT',
                `/api/fanfare/${slug}/events/${eventId}/attendance`,
                answer,
            ),
    });
}

/** The cached lists that show answers: the event lists, the activity feed,
 *  and the attendance tables. */
function answeredLists() {
    const cache = queryClient.getQueryCache();
    return [
        ...cache.findAll({ queryKey: family('events') }),
        ...cache.findAll({ queryKey: family('activity') }),
        ...cache.findAll({ queryKey: family('matrix') }),
    ];
}

/** Whether a read is the next page of an infinite list, not a refresh. */
function isLoadingMore(meta: unknown): boolean {
    const fetchMore = (meta as { fetchMore?: unknown } | null)?.fetchMore;
    return fetchMore !== undefined;
}

/** The key of the answers shown at once, to count those on their way. Each
 *  one adds its event, and the musician when the board answers: a page reads
 *  which answers are on their way from it. */
export const ANSWER_KEY = ['answer-at-once'];

/** The lists to read again once no answer is on its way, by query hash. */
const toRead = new Map<string, QueryKey>();

/** Whether a status on screen and an answer are the same. */
function same(shown: string | null, status: string): boolean {
    return (shown ?? 'NOT_ANSWERED') === status;
}

/** A detail of an answer, such as an instrument or a comment, with no
 *  answer left to go with: the server refused the answer meanwhile, and said
 *  so already. */
export class NoAnswerError extends Error {
    constructor() {
        super('No answer to add to');
        this.name = 'NoAnswerError';
    }
}

/** Retry a write as `idempotentRetry` does, but never a detail left without
 *  an answer: trying again finds none either. */
export function retryDetail(failureCount: number, error: Error): boolean {
    return !(error instanceof NoAnswerError) && retryQuery(failureCount, error);
}

/** A write in the mutation cache, whatever it sends. */
export type AnyWrite = Mutation<unknown, Error, unknown, unknown>;

/** The latest write that `matches` from this device, in `status` if given.
 *  None once the cache has forgotten it. */
export function latestWrite(
    matches: (write: AnyWrite) => boolean,
    status?: MutationStatus,
): AnyWrite | undefined {
    let latest: AnyWrite | undefined;
    for (const write of queryClient.getMutationCache().getAll()) {
        if (!matches(write) || (status && write.state.status !== status)) {
            continue;
        }
        if (!latest || write.mutationId > latest.mutationId) latest = write;
    }
    return latest;
}

/** Whether `event` was read since `write` was sent, with no read to come. */
function readSince(event: QueryKey, write: AnyWrite): boolean {
    const read = queryClient.getQueryState(event);
    return (
        !!read &&
        !read.isInvalidated &&
        read.fetchStatus === 'idle' &&
        read.dataUpdatedAt > write.state.submittedAt
    );
}

/**
 * Whether an answer shown at once still stands, from its latest write. While
 * the write is on its way, it does. Once the server has refused it, it goes,
 * and the server's answer shows again. Once the server has it, it stays
 * until the server's answer, `served`, agrees, or until `event` is read
 * again: someone may have changed it since. Without `served`, it goes.
 */
export function shownAnswerStands(
    latest: AnyWrite | undefined,
    shown: string | null,
    served: string | undefined,
    event: QueryKey,
): boolean {
    const status = latest?.state.status;
    if (status === 'pending') return true;
    if (!latest || status !== 'success' || served === undefined) return false;
    return !same(shown, served) && !readSince(event, latest);
}

/**
 * The answer the server holds, as far as this device knows: the latest one
 * stored from here, among the writes that `match`, unless `event` was read
 * since. Then it is the one read, which `servedIn` finds in the event. None
 * when neither is known.
 */
export function storedAnswer(
    matches: (write: AnyWrite) => boolean,
    event: QueryKey,
    servedIn: (detail: unknown) => string | null | undefined,
): string | undefined {
    const stored = latestWrite(matches, 'success');
    if (stored && !readSince(event, stored)) {
        return (stored.state.variables as { status: string }).status;
    }
    const detail = queryClient.getQueryData(event);
    if (detail === undefined) return undefined;
    return servedIn(detail) ?? 'NOT_ANSWERED';
}

/** The status of a musician in the detail of an event, as the server sent
 *  it. */
export function servedStatus(
    detail: unknown,
    musicianId: string,
): string | null | undefined {
    const { attendances } = detail as {
        attendances?: { musician_id: string; status: string | null }[];
    };
    return attendances?.find((a) => a.musician_id === musicianId)?.status;
}

/**
 * The part of an answer's options that shows the new status at once. On
 * failure, the previous status shows again and a toast gives `failed`.
 * `shown` reads the status on screen, `show` puts one there.
 *
 * The lists that may hold an old answer are read again, but only once every
 * answer has reached the server. A read sent while another answer is on its
 * way would bring back that cell's old answer for a moment.
 */
export function showAnswerAtOnce<TData, TAnswer extends { status: string }>(
    shown: () => string | null,
    show: (status: string | null) => void,
    failed: () => string,
) {
    return {
        mutationKey: ANSWER_KEY,
        onMutate: async ({ status }: TAnswer): Promise<AnswerContext> => {
            // A list read before this answer, such as the refresh on coming
            // back to the app, would put the old status back on screen once
            // it lands (TanStack's optimistic update recipe). A next page
            // being loaded is left alone: it does not hold this event's row
            // twice.
            const interrupted = answeredLists()
                .filter(
                    (query) =>
                        query.state.fetchStatus === 'fetching' &&
                        query.state.data !== undefined &&
                        !isLoadingMore(query.state.fetchMeta),
                )
                .map((query) => query.queryKey);
            await Promise.all(
                interrupted.map((queryKey) =>
                    queryClient.cancelQueries({ queryKey, exact: true }),
                ),
            );
            const previous = shown();
            show(status);
            // Taken after the answer shows: a list whose data is replaced
            // after this point was read, or changed by another answer,
            // meanwhile. A read that brings the same data keeps the same
            // object (TanStack's structural sharing).
            const seen = new Map(
                answeredLists().map((query) => [
                    query.queryHash,
                    query.state.data,
                ]),
            );
            return { previous, interrupted, seen };
        },
        // The reads cut short run again, and so do the lists that changed
        // while the answer was on its way: their data may predate it. So do
        // the lists still being read, such as the first read of new filters:
        // it may have left before the answer. After a failure, every list is
        // read again: the answer put back may be another tap's, which the
        // server never stored.
        onSettled: (
            _data: TData | undefined,
            err: unknown,
            _answer: TAnswer,
            context: AnswerContext | undefined,
        ) => {
            for (const query of answeredLists()) {
                const changed =
                    context?.seen.get(query.queryHash) !== query.state.data;
                const reading =
                    query.state.fetchStatus === 'fetching' &&
                    !isLoadingMore(query.state.fetchMeta);
                if (err || changed || reading)
                    toRead.set(query.queryHash, query.queryKey);
            }
            for (const queryKey of context?.interrupted ?? []) {
                toRead.set(hashKey(queryKey), queryKey);
            }
            // This answer still counts while it settles. An answer waiting
            // behind another to the same cell is paused too, and counts. One
            // paused offline does not hold the others back: it may not resume
            // for long.
            const online = onlineManager.isOnline();
            const others = queryClient.isMutating({
                mutationKey: ANSWER_KEY,
                predicate: (mutation) => online || !mutation.state.isPaused,
            });
            if (others > 1) return;
            for (const queryKey of toRead.values()) void readAgain(queryKey);
            toRead.clear();
        },
        // A later tap on the same button or cell shows its own answer: it
        // stays on screen.
        onError: (
            err: unknown,
            { status }: TAnswer,
            context: AnswerContext | undefined,
        ) => {
            if (same(shown(), status)) show(context?.previous ?? null);
            toaster.error({ description: writeErrorMessage(err, failed) });
        },
        onSuccess: () => {
            void badges.refresh();
        },
    };
}

/** Read a list again. TanStack cannot cut short the first read of a list:
 *  a new read joins it. So the list is read again once that read lands. */
async function readAgain(queryKey: QueryKey): Promise<void> {
    const query = queryClient.getQueryCache().find({ queryKey, exact: true });
    if (
        query?.state.data === undefined &&
        query?.state.fetchStatus === 'fetching'
    )
        await query.fetch().catch(() => {});
    await queryClient.invalidateQueries({ queryKey, exact: true });
}

/** What `showAnswerAtOnce` keeps between the start and the end of a write. */
interface AnswerContext {
    previous: string | null;
    interrupted: QueryKey[];
    /** The data of each list, once the answer showed. */
    seen: Map<string, unknown>;
}

/**
 * The answer of a button that shows the new status at once. On failure, the
 * button shows the previous status again and a toast says why.
 */
export function quickAttendanceOptions(
    slug: string,
    eventId: string,
    shown: () => string | null,
    show: (status: string | null) => void,
) {
    return mutationOptions({
        ...attendanceOptions(slug, eventId),
        ...showAnswerAtOnce<unknown, AttendanceAnswer>(
            shown,
            show,
            m.dashboard_attendanceError,
        ),
        mutationKey: [...ANSWER_KEY, eventId],
    });
}

/** The board records a musician's answer. The instrument for this event
 *  is sent only when given: left out, the server keeps the one it has. */
export interface BoardAnswer {
    musicianId: string;
    status: string;
    alternate_instrument_id?: string | null;
}

/**
 * The board records a musician's answer for an event. Like the musician's own
 * answer, the PUT sets the answer, so it is retried. The answers to one event
 * are sent one at a time. With `musicianId`, only those for that musician are:
 * the answers of a row of the table go out side by side.
 */
export function boardAttendanceOptions(
    slug: string,
    eventId: string,
    musicianId?: string,
) {
    return mutationOptions({
        ...idempotentRetry,
        scope: {
            id: musicianId
                ? `board-attendance-${eventId}-${musicianId}`
                : `board-attendance-${eventId}`,
        },
        mutationFn: ({ musicianId, ...answer }: BoardAnswer) =>
            writeJson(
                'PUT',
                `/api/fanfare/${slug}/events/${eventId}/attendance/${musicianId}`,
                answer,
            ),
    });
}

/**
 * The board's answer for one musician, from a button that shows the new
 * status at once. On failure, the button shows the previous status again and
 * a toast says why.
 *
 * It queues with the board's other answers to the event, such as the musician
 * list's menu: two answers to the same musician never race.
 */
export function boardQuickAttendanceOptions(
    slug: string,
    eventId: string,
    musicianId: string,
    shown: () => string | null,
    show: (status: string | null) => void,
) {
    return mutationOptions({
        ...idempotentRetry,
        scope: { id: `board-attendance-${eventId}` },
        mutationFn: (answer: AttendanceAnswer) =>
            writeJson(
                'PUT',
                `/api/fanfare/${slug}/events/${eventId}/attendance/${musicianId}`,
                answer,
            ),
        ...showAnswerAtOnce<unknown, AttendanceAnswer>(
            shown,
            show,
            m.matrix_updateError,
        ),
        mutationKey: [...ANSWER_KEY, eventId, musicianId],
    });
}
