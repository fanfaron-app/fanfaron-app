import { mutationOptions, type QueryKey } from '@tanstack/svelte-query';
import {
    type Then,
    thenNext,
    uploadForm,
    writeDelete,
    writeJson,
} from '#lib/mutations/write.ts';
import { family } from '#lib/query.ts';
import { badges } from '#lib/stores/badges.ts';
import type { UploadTracker } from '#lib/upload-progress.svelte.ts';

/** A claim the board settles: what it pays back in cents, from nothing to
 *  what was spent, and what it says to the musician, if anything. */
export interface ReimburseItem {
    id: string;
    reimbursed_amount: number;
    note?: string;
}

/** A claim as its creation answers it. */
export interface CreatedExpense {
    id: string;
}

const CLAIMS: readonly QueryKey[] = [
    family('expenses'),
    family('expense'),
    family('activity'),
];

/**
 * What every write on claims shares: the lists and details change, and so
 * do the activity feed (its entries, and the count on an event's expense
 * button) and the board's count of pending claims. The count is refreshed
 * without making the write wait.
 */
function claimsChanged<T>(then: Then<T>) {
    return thenNext(CLAIMS, (answer: T) => {
        void badges.refresh();
        return then(answer);
    });
}

/** A musician, or the board for them, files a claim. */
export function createExpenseOptions(
    slug: string,
    upload: UploadTracker,
    then: Then<CreatedExpense>,
) {
    return mutationOptions({
        ...claimsChanged(then),
        mutationFn: (form: FormData) =>
            uploadForm<CreatedExpense>(
                `/api/fanfare/${slug}/expenses`,
                form,
                upload,
                'POST',
            ),
    });
}

/** The author or the board changes a claim. */
export function updateExpenseOptions(
    slug: string,
    expenseId: string,
    upload: UploadTracker,
    then: Then<undefined>,
) {
    return mutationOptions({
        ...claimsChanged(then),
        mutationFn: (form: FormData) =>
            uploadForm<undefined>(
                `/api/fanfare/${slug}/expenses/${expenseId}`,
                form,
                upload,
                'PATCH',
            ),
    });
}

/** The author or the board deletes a claim. */
export function deleteExpenseOptions(
    slug: string,
    expenseId: string,
    then: Then<undefined>,
) {
    return mutationOptions({
        ...claimsChanged(then),
        mutationFn: () =>
            writeDelete(`/api/fanfare/${slug}/expenses/${expenseId}`),
    });
}

/** The board reimburses pending claims, each with its own amount. */
export function reimburseOptions(slug: string, then: Then<undefined>) {
    return mutationOptions({
        ...claimsChanged(then),
        mutationFn: (items: ReimburseItem[]) =>
            writeJson('POST', `/api/fanfare/${slug}/expenses/reimburse`, {
                items,
            }),
    });
}
