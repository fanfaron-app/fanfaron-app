import * as m from '#lib/paraglide/messages.js';
import { ListSearch } from '#lib/stores/listSearch.svelte.ts';

/** The search of the setlists view, and its toggle for the archived setlists. */
export const setlistSearch = new ListSearch({
    search: m.setlists_search,
    placeholder: m.setlists_searchPlaceholder,
    archives: m.setlists_archives,
});
