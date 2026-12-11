import { redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import { ALL_SCOPE, inAggregate } from '#lib/nav.ts';
import { userFanfares } from '#lib/stores/auth.ts';

/** Sends the board to its first directory: the section root is a page for a
 *  member only, whose own claims make one list with no tab above it. */
export async function load({
    params,
    parent,
}: {
    params: { slug: string };
    parent: () => Promise<{ musician?: { is_board: boolean } }>;
}) {
    // Awaited for the sequencing as much as the data: the aggregated scope
    // loads no band and has to read the membership store, which the protected
    // layout fills. Without this the two loads race and the board lands here.
    const { musician } = await parent();
    const isBoard =
        params.slug === ALL_SCOPE
            ? get(userFanfares).some((f) => inAggregate(f) && f.is_board)
            : (musician?.is_board ?? false);
    if (isBoard) {
        throw redirect(302, `/fanfare/${params.slug}/expenses/by-musician`);
    }
    return {};
}
