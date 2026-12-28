import type { MutationStatus } from '@tanstack/svelte-query';
import { afterEach, describe, expect, it } from 'vitest';
import {
    ANSWER_KEY,
    type AnyWrite,
    latestWrite,
    servedStatus,
    shownAnswerStands,
    storedAnswer,
} from '#lib/mutations/attendance.ts';
import { qk, queryClient } from '#lib/query.ts';

const EVENT = qk.event('brass', 'e1');
/** When the answers below were sent. */
const SENT = Date.parse('2027-03-01T12:00:00Z');

afterEach(() => {
    queryClient.clear();
});

/** An answer to the event, written from this device and now in `status`. */
function answer(
    status: MutationStatus,
    variables: { status: string },
    eventId = 'e1',
): AnyWrite {
    return queryClient
        .getMutationCache()
        .build<unknown, Error, unknown, unknown>(
            queryClient,
            { mutationKey: [...ANSWER_KEY, eventId] },
            {
                context: undefined,
                data: undefined,
                error: null,
                failureCount: 0,
                failureReason: null,
                isPaused: false,
                status,
                variables,
                submittedAt: SENT,
            },
        );
}

/** Whether a write is an answer to the event e1. */
function toEvent(write: AnyWrite): boolean {
    return write.options.mutationKey?.[1] === 'e1';
}

/** The event as read from the server `ms` after the answer was sent. */
function readEvent(ms: number, status: string | null = 'ABSENT') {
    queryClient.setQueryData(
        EVENT,
        { attendances: [{ musician_id: 'me', status }] },
        { updatedAt: SENT + ms },
    );
}

describe('latestWrite', () => {
    it('finds the latest write that matches', () => {
        answer('success', { status: 'PRESENT' });
        const latest = answer('error', { status: 'ABSENT' });
        answer('success', { status: 'MAYBE' }, 'e2');
        expect(latestWrite(toEvent)).toBe(latest);
    });

    it('finds the latest in the status asked for', () => {
        const stored = answer('success', { status: 'PRESENT' });
        answer('error', { status: 'ABSENT' });
        expect(latestWrite(toEvent, 'success')).toBe(stored);
        expect(latestWrite(toEvent, 'pending')).toBeUndefined();
    });
});

describe('shownAnswerStands', () => {
    it('stands while the answer is on its way', () => {
        const write = answer('pending', { status: 'PRESENT' });
        readEvent(1_000);
        expect(shownAnswerStands(write, 'PRESENT', 'ABSENT', EVENT)).toBe(true);
        expect(shownAnswerStands(write, 'PRESENT', undefined, EVENT)).toBe(
            true,
        );
    });

    it('goes once the server refused it', () => {
        const write = answer('error', { status: 'PRESENT' });
        expect(shownAnswerStands(write, 'PRESENT', 'ABSENT', EVENT)).toBe(
            false,
        );
    });

    it('goes with no write left to show it', () => {
        expect(shownAnswerStands(undefined, 'PRESENT', 'ABSENT', EVENT)).toBe(
            false,
        );
    });

    it('holds once stored, until the server agrees', () => {
        const write = answer('success', { status: 'PRESENT' });
        readEvent(-1_000);
        expect(shownAnswerStands(write, 'PRESENT', 'ABSENT', EVENT)).toBe(true);
        expect(shownAnswerStands(write, 'PRESENT', 'PRESENT', EVENT)).toBe(
            false,
        );
    });

    it('reads no status as no answer', () => {
        const write = answer('success', { status: 'NOT_ANSWERED' });
        expect(shownAnswerStands(write, null, 'NOT_ANSWERED', EVENT)).toBe(
            false,
        );
    });

    it('goes once stored when the event is read again', () => {
        // Someone may have changed it since: the server's answer shows.
        const write = answer('success', { status: 'PRESENT' });
        readEvent(1_000);
        expect(shownAnswerStands(write, 'PRESENT', 'ABSENT', EVENT)).toBe(
            false,
        );
    });

    it('holds once stored while a read of the event is still to come', () => {
        const write = answer('success', { status: 'PRESENT' });
        readEvent(1_000);
        queryClient.getQueryCache().find({ queryKey: EVENT })?.setState({
            isInvalidated: true,
        });
        expect(shownAnswerStands(write, 'PRESENT', 'ABSENT', EVENT)).toBe(true);
        queryClient.getQueryCache().find({ queryKey: EVENT })?.setState({
            isInvalidated: false,
            fetchStatus: 'fetching',
        });
        expect(shownAnswerStands(write, 'PRESENT', 'ABSENT', EVENT)).toBe(true);
    });

    it('goes once stored when the page has no answer from the server', () => {
        const write = answer('success', { status: 'PRESENT' });
        expect(shownAnswerStands(write, 'PRESENT', undefined, EVENT)).toBe(
            false,
        );
    });
});

describe('storedAnswer', () => {
    const served = (detail: unknown) => servedStatus(detail, 'me');

    it('is the answer stored from this device until a later read', () => {
        answer('success', { status: 'PRESENT' });
        readEvent(-1_000, 'ABSENT');
        expect(storedAnswer(toEvent, EVENT, served)).toBe('PRESENT');
    });

    it('is the answer read once the event is read again', () => {
        answer('success', { status: 'PRESENT' });
        readEvent(1_000, 'ABSENT');
        expect(storedAnswer(toEvent, EVENT, served)).toBe('ABSENT');
    });

    it('never is an answer the server has not stored', () => {
        answer('pending', { status: 'PRESENT' });
        answer('error', { status: 'MAYBE' });
        readEvent(-1_000, 'ABSENT');
        expect(storedAnswer(toEvent, EVENT, served)).toBe('ABSENT');
    });

    it('reads no status as no answer', () => {
        readEvent(0, null);
        expect(storedAnswer(toEvent, EVENT, served)).toBe('NOT_ANSWERED');
    });

    it('is unknown with no write and no event read', () => {
        expect(storedAnswer(toEvent, EVENT, served)).toBeUndefined();
    });
});

describe('servedStatus', () => {
    it('is the status of the musician in the event', () => {
        const detail = {
            attendances: [
                { musician_id: 'other', status: 'PRESENT' },
                { musician_id: 'me', status: 'ABSENT' },
            ],
        };
        expect(servedStatus(detail, 'me')).toBe('ABSENT');
        expect(servedStatus(detail, 'nobody')).toBeUndefined();
        expect(servedStatus({}, 'me')).toBeUndefined();
    });
});
