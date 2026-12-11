import { Funnel } from '@lucide/svelte';
import { createContext } from 'svelte';
import * as m from '#lib/paraglide/messages.js';
import type { HeaderAction } from '#lib/stores/headerActions.ts';

/**
 * The header actions of the event list, which the events layout owns: the
 * filters and the table. The list page puts them in its own header on a
 * phone, where the layout's header does not show.
 */
export const [getEventListActions, setEventListActions] =
    createContext<() => HeaderAction[]>();

/** The header action that opens the event filters, with the count of those
 *  in use. The label stays the same: the headers key their actions on it.
 *  It only reads, so it stays usable offline. */
export function filtersAction(count: number, open: () => void): HeaderAction {
    return {
        icon: Funnel,
        label: m.events_filters(),
        onclick: open,
        badge: count,
        opensDialog: true,
        offlineSafe: true,
    };
}
