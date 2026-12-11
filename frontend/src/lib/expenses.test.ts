import { describe, expect, it } from 'vitest';
import {
    claimEventLabel,
    claimsInOrder,
    expenseStatusText,
    purchaseDayInput,
    shareOf,
    todayInput,
} from '#lib/expenses.ts';

describe('claimsInOrder', () => {
    it('puts the pending claims first, each part in its order', () => {
        const claims = [
            { id: 'a', status: 'REIMBURSED' },
            { id: 'b', status: 'PENDING' },
            { id: 'c', status: 'REIMBURSED' },
            { id: 'd', status: 'PENDING' },
        ];
        expect(claimsInOrder(claims).map((c) => c.id)).toEqual([
            'b',
            'd',
            'a',
            'c',
        ]);
    });
});

describe('expenseStatusText', () => {
    it('colours each status, and an unknown one plainly', () => {
        expect(expenseStatusText('PENDING')).toBe('text-warning-700-300');
        expect(expenseStatusText('REIMBURSED')).toBe('text-success-700-300');
        expect(expenseStatusText('OTHER')).toBe('text-surface-600-400');
    });
});

describe('shareOf', () => {
    it.each([
        [2500, 50, 1250],
        [3840, 100, 3840],
        [999, 33, 330],
        [1, 50, 1],
        [2500, 0, 0],
    ])('takes %i cents at %i %% as %i cents', (cents, rate, expected) => {
        expect(shareOf(cents, rate)).toBe(expected);
    });
});

describe('claimEventLabel', () => {
    const claim = {
        event_id: 'e1',
        event_name: 'Rehearsal',
        event_start_date: '2099-06-02T00:00:00Z',
        event_all_day: true,
        spent_on: null,
    };

    it('gives the event with its day', () => {
        expect(claimEventLabel(claim)).toBe('Rehearsal · Jun 2, 2099');
    });

    it('names an event with no name by its type', () => {
        expect(
            claimEventLabel({
                ...claim,
                event_name: null,
                event_type: 'RESIDENCY',
            }),
        ).toBe('Residency · Jun 2, 2099');
    });

    it('gives "No event" with the day of the purchase', () => {
        expect(
            claimEventLabel({
                ...claim,
                event_id: null,
                event_name: null,
                event_start_date: null,
                spent_on: '2099-06-02',
            }),
        ).toBe('No event · Jun 2, 2099');
    });
});

describe('todayInput', () => {
    it('writes the local day as a date field does', () => {
        expect(todayInput(new Date(2026, 0, 5, 23, 30))).toBe('2026-01-05');
    });
});

describe('purchaseDayInput', () => {
    it('keeps the day of a claim with no event', () => {
        expect(
            purchaseDayInput({
                spent_on: '2026-03-03',
                event_start_date: null,
                event_all_day: false,
            }),
        ).toBe('2026-03-03');
    });

    it('takes the day of the event a claim leaves', () => {
        expect(
            purchaseDayInput({
                spent_on: null,
                event_start_date: '2026-03-03T00:00:00Z',
                event_all_day: true,
            }),
        ).toBe('2026-03-03');
        const evening = new Date(2026, 2, 3, 20, 30);
        expect(
            purchaseDayInput({
                spent_on: null,
                event_start_date: evening.toISOString(),
                event_all_day: false,
            }),
        ).toBe('2026-03-03');
    });
});
