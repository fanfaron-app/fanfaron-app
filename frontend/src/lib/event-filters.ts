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
    'DRAFT',
    'DELETED',
];
/** The statuses only the board may filter on. */
const BOARD_STATUSES: readonly string[] = ['DRAFT', 'DELETED'];

/** The statuses shown unless the user picks others. The board's agenda shows
 *  the drafts too. */
export function defaultStatuses(board: boolean): string[] {
    return ['PENDING', 'CONFIRMED', ...(board ? ['DRAFT'] : [])];
}

/** The statuses a user may filter on. Only the board sees the drafts and the
 *  deleted events. */
export function statusChoices(board: boolean): readonly string[] {
    return board
        ? EVENT_STATUSES
        : EVENT_STATUSES.filter((status) => !BOARD_STATUSES.includes(status));
}

/** The status the lists show for an event. A deleted one or a draft shows as
 *  such, whatever its own status is. */
export function listedStatus(event: {
    confirmation_status: string;
    deleted_at?: string | null;
    is_draft?: boolean;
}): string {
    if (event.deleted_at) return 'DELETED';
    return event.is_draft ? 'DRAFT' : event.confirmation_status;
}

/** Whether a user sees the drafts and the deleted events of a scope: those of
 *  the bands they are on the board of. */
export function seesHidden(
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
        is_draft?: boolean;
    },
    { statuses, typeIds }: EventFilterChoice,
): boolean {
    if (!statuses.includes(listedStatus(event))) return false;
    const byType = typeIds.length > 0 && typeIds.length < EVENT_TYPES.length;
    return (
        !byType || (!!event.event_type && typeIds.includes(event.event_type))
    );
}

/** The filters every band starts with: the default statuses, every type. */
export function defaultFilters(board: boolean): EventFilterChoice {
    return { statuses: defaultStatuses(board), typeIds: [...EVENT_TYPES] };
}

/** Whether the statuses are the default ones. */
export function isDefaultStatuses(
    statuses: readonly string[],
    board: boolean,
): boolean {
    return sameSet(statuses, defaultStatuses(board));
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
    board: boolean,
): number {
    const defaults = defaultStatuses(board);
    const added = statuses.filter((s) => !defaults.includes(s)).length;
    const removed = defaults.filter((s) => !statuses.includes(s)).length;
    const leftOut = EVENT_TYPES.filter((t) => !typeIds.includes(t)).length;
    return added + removed + leftOut;
}

/** Whether the filters hide events the defaults show: a default status or a
 *  type left out. Adding a status only shows more. */
export function filtersHideEvents(
    statuses: readonly string[],
    typeIds: readonly string[],
    board: boolean,
): boolean {
    return (
        defaultStatuses(board).some((s) => !statuses.includes(s)) ||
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

/** What the storage holds for a scope. */
interface KeptFilters extends Partial<EventFilterChoice> {
    /** The board hid the drafts. Kept apart from the statuses: the table and
     *  the filters kept before the drafts existed say nothing of them. */
    hidesDrafts?: boolean;
}

/** What is kept for a scope, or null. */
function readKept(scope: string): KeptFilters | null {
    const raw = localStorage.getItem(PREFIX + scope);
    return raw ? (JSON.parse(raw) as KeptFilters) : null;
}

/** The filters kept for a scope, or null if none are. `board` tells whether
 *  the page may show the drafts and the deleted events. */
export function rememberedFilters(
    scope: string,
    board: boolean,
): EventFilterChoice | null {
    try {
        const parsed = readKept(scope);
        if (!parsed) return null;
        // Each list stands on its own: a type the app dropped does not take
        // the statuses with it.
        const statuses = known(
            parsed.statuses,
            statusChoices(board),
            defaultStatuses(board),
        );
        if (board && !parsed.hidesDrafts && !statuses.includes('DRAFT'))
            statuses.push('DRAFT');
        return {
            statuses,
            typeIds: known(parsed.typeIds, EVENT_TYPES, EVENT_TYPES),
        };
    } catch {
        // Storage blocked or a value from elsewhere: nothing is kept.
        return null;
    }
}

/** Keep the filters the user picked. The default ones are not kept: coming
 *  back to them is the same as having none. A page without the drafts, such as
 *  the table, leaves the choice made for them as it is. */
export function rememberFilters(
    scope: string,
    choice: EventFilterChoice,
    board: boolean,
): void {
    try {
        const hidesDrafts = board
            ? !choice.statuses.includes('DRAFT')
            : rememberedDraftsHidden(scope);
        if (
            isDefaultStatuses(choice.statuses, board) &&
            isEveryType(choice.typeIds) &&
            !hidesDrafts
        )
            localStorage.removeItem(PREFIX + scope);
        else
            localStorage.setItem(
                PREFIX + scope,
                JSON.stringify({
                    ...choice,
                    ...(hidesDrafts ? { hidesDrafts } : {}),
                }),
            );
    } catch {
        // Storage blocked: the filter holds for this visit only.
    }
}

/** Whether the board hid the drafts of a scope. */
function rememberedDraftsHidden(scope: string): boolean {
    try {
        return readKept(scope)?.hidesDrafts ?? false;
    } catch {
        return false;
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
 *  may show the drafts and the deleted events. */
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
                defaultStatuses(board),
            ),
            typeIds: known(type?.split(','), EVENT_TYPES, EVENT_TYPES),
        };
    return rememberedFilters(scope, board) ?? defaultFilters(board);
}

/** Write the filters into a link's query, leaving out the default ones. */
export function writeFilters(
    params: URLSearchParams,
    choice: EventFilterChoice,
    board: boolean,
): void {
    if (isDefaultStatuses(choice.statuses, board)) params.delete('status');
    else params.set('status', choice.statuses.join(','));
    if (isEveryType(choice.typeIds) || choice.typeIds.length === 0)
        params.delete('type');
    else params.set('type', choice.typeIds.join(','));
}
