import * as m from '#lib/paraglide/messages.js';
import { ListSearch } from '#lib/stores/listSearch.svelte.ts';

/** The search of the setlists view, and its toggle for the inactive setlists. */
export const setlistSearch = new ListSearch({
    search: m.setlists_search,
    placeholder: m.setlists_searchPlaceholder,
    showInactive: m.setlists_showInactive,
});
