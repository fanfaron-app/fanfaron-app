import * as m from '#lib/paraglide/messages.js';
import { ListSearch } from '#lib/stores/listSearch.svelte.ts';

/** The search of the pieces list, and its toggle for the inactive pieces. */
export const pieceSearch = new ListSearch({
    search: m.partitions_search,
    placeholder: m.partitions_searchPlaceholder,
    showInactive: m.partitions_showInactive,
});
