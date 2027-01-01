/**
 * The event filters this device keeps for each account and band, so a habit
 * such as "never rehearsals in this band" holds from one visit to the next.
 * Only the statuses and the types: whether past or upcoming events are shown,
 * and the list or the table, are the choice of the moment.
 *
 * A link that carries filters of its own wins for that visit and leaves these
 * alone: they change only when the user changes the filter.
 */
import { EVENT_TYPES } from '#lib/eventTypes.ts';
import { ALL_SCOPE } from '#lib/nav.ts';

export interface EventFilterChoice {
    statuses: string[];
    typeIds: string[];
}

export const EVENT_STATUSES: readonly string[] = [
    'PENDING',
    'CONFIRMED',
    'CANCELLED',
    'DELETED',
];
export const DEFAULT_STATUSES: readonly string[] = ['PENDING', 'CONFIRMED'];

/** The statuses a user may filter on. Only the board sees the deleted
 *  events. */
export function statusChoices(board: boolean): readonly string[] {
    return board
        ? EVENT_STATUSES
        : EVENT_STATUSES.filter((status) => status !== 'DELETED');
}

/** The status the lists show for an event. A deleted one shows as such,
 *  whatever its status was. */
export function listedStatus(event: {
    confirmation_status: string;
    deleted_at?: string | null;
}): string {
    return event.deleted_at ? 'DELETED' : event.confirmation_status;
}

/** Whether a user sees the deleted events of a scope: those of the bands they
 *  are on the board of. */
export function seesDeleted(
    scope: string,
    fanfares: { slug: string; is_board: boolean }[],
): boolean {
    return fanfares.some(
        (band) => band.is_board && (scope === ALL_SCOPE || band.slug === scope),
    );
}

const PREFIX = 'event-filters:';

/** Whether two lists hold the same values, in any order. */
function sameSet(a: readonly string[], b: readonly string[]): boolean {
    return a.length === b.length && b.every((value) => a.includes(value));
}

/** Whether an event passes the filters, as the API reads them: every type
 *  ticked, or none, is no type filter. */
export function passesFilters(
    event: {
        confirmation_status: string;
        event_type: string | null;
        deleted_at?: string | null;
    },
    { statuses, typeIds }: EventFilterChoice,
): boolean {
    if (!statuses.includes(listedStatus(event))) return false;
    const byType = typeIds.length > 0 && typeIds.length < EVENT_TYPES.length;
    return (
        !byType || (!!event.event_type && typeIds.includes(event.event_type))
    );
}

/** The filters every band starts with: confirmed and pending, every type. */
export function defaultFilters(): EventFilterChoice {
    return { statuses: [...DEFAULT_STATUSES], typeIds: [...EVENT_TYPES] };
}

/** Whether the statuses are the default ones. */
export function isDefaultStatuses(statuses: readonly string[]): boolean {
    return sameSet(statuses, DEFAULT_STATUSES);
}

/** Whether every type is picked. */
export function isEveryType(typeIds: readonly string[]): boolean {
    return sameSet(typeIds, EVENT_TYPES);
}

/** How far the filters are from the defaults: each status added or removed,
 *  and each type left out. */
export function activeFilterCount(
    statuses: readonly string[],
    typeIds: readonly string[],
): number {
    const added = statuses.filter((s) => !DEFAULT_STATUSES.includes(s)).length;
    const removed = DEFAULT_STATUSES.filter(
        (s) => !statuses.includes(s),
    ).length;
    const leftOut = EVENT_TYPES.filter((t) => !typeIds.includes(t)).length;
    return added + removed + leftOut;
}

/** Whether the filters hide events the defaults show: a default status or a
 *  type left out. Adding a status only shows more. */
export function filtersHideEvents(
    statuses: readonly string[],
    typeIds: readonly string[],
): boolean {
    return (
        DEFAULT_STATUSES.some((s) => !statuses.includes(s)) ||
        !isEveryType(typeIds)
    );
}

/** The key of the filters kept for an account in a band (its slug, or
 *  `all`). */
export function filterScope(userId: string, band: string): string {
    return `${userId}:${band}`;
}

/** The values the app still knows, or the fallback if none is left. */
function known(
    values: unknown,
    allowed: readonly string[],
    fallback: readonly string[],
): string[] {
    const kept = Array.isArray(values)
        ? values.filter(
              (value): value is string =>
                  typeof value === 'string' && allowed.includes(value),
          )
        : [];
    return kept.length > 0 ? kept : [...fallback];
}

/** The filters kept for a scope, or null if none are. `board` tells whether
 *  the page may show the deleted events. */
export function rememberedFilters(
    scope: string,
    board: boolean,
): EventFilterChoice | null {
    try {
        const raw = localStorage.getItem(PREFIX + scope);
        if (!raw) return null;
        const parsed = JSON.parse(raw) as Partial<EventFilterChoice>;
        // Each list stands on its own: a type the app dropped does not take
        // the statuses with it.
        return {
            statuses: known(
                parsed.statuses,
                statusChoices(board),
                DEFAULT_STATUSES,
            ),
            typeIds: known(parsed.typeIds, EVENT_TYPES, EVENT_TYPES),
        };
    } catch {
        // Storage blocked or a value from elsewhere: nothing is kept.
        return null;
    }
}

/** Keep the filters the user picked. The default ones are not kept: coming
 *  back to them is the same as having none. */
export function rememberFilters(
    scope: string,
    choice: EventFilterChoice,
): void {
    try {
        if (isDefaultStatuses(choice.statuses) && isEveryType(choice.typeIds))
            localStorage.removeItem(PREFIX + scope);
        else localStorage.setItem(PREFIX + scope, JSON.stringify(choice));
    } catch {
        // Storage blocked: the filter holds for this visit only.
    }
}

const CONFLICTS_PREFIX = 'event-conflicts:';

/** Whether the list shows the clashes with the other bands in a scope. It
 *  does unless the user hid them there. */
export function conflictsShown(scope: string): boolean {
    try {
        return localStorage.getItem(CONFLICTS_PREFIX + scope) !== 'hidden';
    } catch {
        return true;
    }
}

/** Keep whether the list shows the clashes in a scope. Showing them is the
 *  default, so only hiding them is kept. */
export function rememberConflicts(scope: string, shown: boolean): void {
    try {
        if (shown) localStorage.removeItem(CONFLICTS_PREFIX + scope);
        else localStorage.setItem(CONFLICTS_PREFIX + scope, 'hidden');
    } catch {
        // Storage blocked: the choice holds for this visit only.
    }
}

/** The filters a page opens with: the link's when it carries some, else the
 *  ones kept for the scope, else the defaults. `board` tells whether the page
 *  may show the deleted events. */
export function startingFilters(
    params: Pick<URLSearchParams, 'get'>,
    scope: string,
    board: boolean,
): EventFilterChoice {
    const status = params.get('status');
    const type = params.get('type');
    if (status || type)
        return {
            statuses: known(
                status?.split(','),
                statusChoices(board),
                DEFAULT_STATUSES,
            ),
            typeIds: known(type?.split(','), EVENT_TYPES, EVENT_TYPES),
        };
    return rememberedFilters(scope, board) ?? defaultFilters();
}

/** Write the filters into a link's query, leaving out the default ones. */
export function writeFilters(
    params: URLSearchParams,
    choice: EventFilterChoice,
): void {
    if (isDefaultStatuses(choice.statuses)) params.delete('status');
    else params.set('status', choice.statuses.join(','));
    if (isEveryType(choice.typeIds) || choice.typeIds.length === 0)
        params.delete('type');
    else params.set('type', choice.typeIds.join(','));
}
