import { queryOptions } from '@tanstack/svelte-query';
import { apiQuery, qk } from '#lib/query.ts';

/** A kind of expense the band reimburses, as the API serves it. */
export interface ExpenseCategory {
    id: string;
    name: string;
    /** The share of a claim reimbursed by default, as a whole percentage. */
    rate: number;
}

/** The band's expense categories, by name. */
export function expenseCategoriesOptions(slug: string) {
    return queryOptions({
        queryKey: qk.expenseCategories(slug),
        queryFn: () =>
            apiQuery<ExpenseCategory[]>(
                `/api/fanfare/${slug}/expense-categories`,
            ),
    });
}
