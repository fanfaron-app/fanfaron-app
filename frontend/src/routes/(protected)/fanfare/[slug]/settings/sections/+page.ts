import { loadBand } from '#lib/fanfare-context.ts';
import { requireBoard } from '#lib/route-guards.ts';

/** The band as the server holds it. The form is seeded from it once, so never
 *  from a copy saved on the device: a switch would show a section on that was
 *  turned off since. After the layout, which sends a user without access
 *  away. Only the board turns sections on and off. */
export async function load({
    params,
    parent,
}: {
    params: { slug: string };
    parent: () => Promise<{ musician?: { is_board: boolean } | null }>;
}) {
    const { musician } = await parent();
    requireBoard(musician, `/fanfare/${params.slug}/settings`);
    const { fanfare } = await loadBand(params.slug, true, true);
    return { fanfare };
}
