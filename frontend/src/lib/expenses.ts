import type { Attachment } from '#lib/attachments.ts';
import { eventRefLabel } from '#lib/eventTypes.ts';
import { formatDay } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';
import type { ExpenseCategory } from '#lib/queries/expense-categories.ts';

/** The category a claim falls under, as a claim carries it. */
export type ExpenseCategoryRef = ExpenseCategory;

/** A claim as the API serves it, field for field.
 *
 * Written from `_serialize_expense` in the backend rather than inferred from
 * what a page happened to read, which is how a shape like this drifts. Amounts
 * are in cents, as integers. */
export interface ExpenseDetail {
    id: string;
    category: ExpenseCategoryRef | null;
    amount: number;
    comment: string | null;
    status: string;
    reimbursed_amount: number | null;
    /** What the board said to the musician when it settled the claim.
     *  Absent from a copy cached before the API sent it. */
    board_note?: string | null;
    /** When the board decided. Absent from a copy cached before the API sent it. */
    decided_at?: string | null;
    /** None for a purchase outside any event. */
    event_id: string | null;
    event_name: string | null;
    event_group_name?: string | null;
    event_type?: string | null;
    event_start_date: string | null;
    event_all_day: boolean;
    /** The day of a purchase outside any event. Absent from a copy cached
     *  before the API sent it. */
    spent_on?: string | null;
    musician_id: string;
    musician_name: string;
    musician_avatar: string | null;
    attachments: Attachment[];
    created_at: string;
}

/** Skeleton badge preset for a claim status. */
export function expenseStatusBadge(status: string): string {
    const classes: Record<string, string> = {
        PENDING: 'preset-filled-warning-500',
        REIMBURSED: 'preset-filled-success-500',
    };
    return classes[status] ?? 'preset-filled-surface-500';
}

/** Text colour for a claim status written as a word. */
export function expenseStatusText(status: string): string {
    const classes: Record<string, string> = {
        PENDING: 'text-warning-700-300',
        REIMBURSED: 'text-success-700-300',
    };
    return classes[status] ?? 'text-surface-600-400';
}

/** Localized label for a claim status. */
export function expenseStatusLabel(status: string): string {
    const labels: Record<string, string> = {
        PENDING: m.expenses_pending(),
        REIMBURSED: m.expenses_reimbursed(),
    };
    return labels[status] ?? status;
}

/** The claims a musician's or an event's page lists: every status. A claim
 *  opened from there carries them, so its swipe stays in that list. REFUSED
 *  no longer occurs, but it stays in the query key, so the lists saved for
 *  offline use keep working. */
export const DRILL_DOWN_STATUSES = 'PENDING,REIMBURSED,REFUSED';

/** A musician's or an event's claims in the order their page shows them: the
 *  pending ones first, then the rest. */
export function claimsInOrder<T extends { status: string }>(claims: T[]): T[] {
    return [
        ...claims.filter((c) => c.status === 'PENDING'),
        ...claims.filter((c) => c.status !== 'PENDING'),
    ];
}

/** The part of an amount a share stands for, to the cent. Both in cents, the
 *  share as a whole percentage. */
export function shareOf(cents: number, rate: number): number {
    return Math.round((cents * rate) / 100);
}

/** What a claim reads as: its category, or "No category". */
export function expenseTitle(claim: {
    category?: ExpenseCategoryRef | null;
}): string {
    return claim.category?.name ?? m.expenses_noCategory();
}

/** What a page address says in place of an event id, for the claims with no
 *  event. The API takes the same value as a filter. */
export const NO_EVENT = 'none';

/** Today on this device, as a date field writes it (YYYY-MM-DD). */
export function todayInput(now = new Date()): string {
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/** The day a claim's purchase starts from on the edit form: its own day, else
 *  its event's day, as when the event is deleted, else today. */
export function purchaseDayInput(claim: {
    spent_on?: string | null;
    event_start_date: string | null;
    event_all_day: boolean;
}): string {
    if (claim.spent_on) return claim.spent_on;
    if (!claim.event_start_date) return todayInput();
    // An all-day event is stored at midnight UTC: its day is the date written.
    if (claim.event_all_day) return claim.event_start_date.slice(0, 10);
    return todayInput(new Date(claim.event_start_date));
}

/** The event of a claim, with its day: several events share a name. A claim
 *  with no event reads "No event", with the day of the purchase. */
export function claimEventLabel(claim: {
    event_id?: string | null;
    event_name: string | null;
    event_group_name?: string | null;
    event_type?: string | null;
    event_start_date: string | null;
    event_all_day: boolean;
    spent_on?: string | null;
}): string {
    if (claim.event_id === null) {
        const day = claim.spent_on ? formatDay(claim.spent_on, true) : '';
        return [m.expenses_noEvent(), day].filter(Boolean).join(' · ');
    }
    const day = claim.event_start_date
        ? formatDay(claim.event_start_date, claim.event_all_day)
        : '';
    return [eventRefLabel(claim), day].filter(Boolean).join(' · ');
}
