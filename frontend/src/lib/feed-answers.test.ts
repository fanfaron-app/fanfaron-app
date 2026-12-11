import { beforeEach, expect, it } from 'vitest';
import {
    answerInTables,
    showAnswerInEventLists,
    showAnswerInTables,
} from '#lib/feed-answers.ts';
import { queryClient } from '#lib/query.ts';

beforeEach(() => {
    queryClient.clear();
});

/** An attendance table in pages, as the cache holds it. */
function paged(
    ...tables: { events: { id: string }[]; attendances: object }[]
): object {
    return {
        pages: tables.map((table) => ({ current_musician_id: 'me', ...table })),
        pageParams: tables.map((_, index) => index || null),
    };
}

it('shows my answer in the attendance tables that hold the event', () => {
    const withEvent = ['matrix', 'brass', { side: 'upcoming' }];
    const without = ['matrix', 'brass', { side: 'ended' }];
    queryClient.setQueryData(
        withEvent,
        paged(
            { events: [{ id: 'e0' }], attendances: {} },
            { events: [{ id: 'e1' }], attendances: { 'e1:other': 'ABSENT' } },
        ),
    );
    const past = paged({ events: [{ id: 'e0' }], attendances: {} });
    queryClient.setQueryData(without, past);

    showAnswerInEventLists('e1', 'PRESENT');

    expect(queryClient.getQueryData(withEvent)).toMatchObject({
        pages: [
            { attendances: {} },
            { attendances: { 'e1:other': 'ABSENT', 'e1:me': 'PRESENT' } },
        ],
    });
    expect(queryClient.getQueryData(without)).toBe(past);
});

it('clears my answer in a table when I take it back', () => {
    const key = ['matrix', 'brass', { side: 'upcoming' }];
    queryClient.setQueryData(
        key,
        paged({ events: [{ id: 'e1' }], attendances: { 'e1:me': 'MAYBE' } }),
    );

    showAnswerInEventLists('e1', null);

    expect(
        queryClient.getQueryData<{ pages: { attendances: object }[] }>(key)
            ?.pages[0].attendances,
    ).toEqual({});
});

it("shows another musician's answer in the tables, and reads it back", () => {
    const key = ['matrix', 'brass', { side: 'upcoming' }];
    queryClient.setQueryData(
        key,
        paged({ events: [{ id: 'e1' }], attendances: {} }),
    );

    showAnswerInTables('e1', 'other', 'ABSENT');

    expect(answerInTables('e1', 'other')).toBe('ABSENT');
    expect(answerInTables('e1', 'me')).toBe('NOT_ANSWERED');
    expect(answerInTables('e2', 'other')).toBe('NOT_ANSWERED');
});

/** An event list in pages, as the cache holds it. */
function eventPages(...items: object[]): object {
    return { pages: [{ items }], pageParams: [null] };
}

it('shows the instrument of my answer in the event lists', () => {
    const key = ['events', 'brass', { filter: 'upcoming' }];
    queryClient.setQueryData(
        key,
        eventPages(
            {
                id: 'e1',
                my_status: 'PRESENT',
                my_alternate_instrument_kind: null,
            },
            { id: 'e2', my_status: null },
        ),
    );

    showAnswerInEventLists('e1', 'PRESENT', 'snare_drum');

    expect(queryClient.getQueryData(key)).toMatchObject({
        pages: [
            {
                items: [
                    { id: 'e1', my_alternate_instrument_kind: 'snare_drum' },
                    { id: 'e2', my_status: null },
                ],
            },
        ],
    });
});

it('leaves the instrument alone when the answer does not give one', () => {
    const key = ['events', 'brass', { filter: 'upcoming' }];
    queryClient.setQueryData(
        key,
        eventPages({
            id: 'e1',
            my_status: 'PRESENT',
            my_alternate_instrument_kind: 'snare_drum',
        }),
    );

    showAnswerInEventLists('e1', 'MAYBE');

    expect(queryClient.getQueryData(key)).toMatchObject({
        pages: [
            {
                items: [
                    {
                        my_status: 'MAYBE',
                        my_alternate_instrument_kind: 'snare_drum',
                    },
                ],
            },
        ],
    });
});
