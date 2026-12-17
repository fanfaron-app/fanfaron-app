import { loadBand } from '#lib/fanfare-context.ts';

/** The band as the server holds it. The form is seeded from it once, so never
 *  from a copy saved on the device: a switch would show a section on that was
 *  turned off since. After the layout, which sends a user without access
 *  away. */
export async function load({
    params,
    parent,
}: {
    params: { slug: string };
    parent: () => Promise<unknown>;
}) {
    await parent();
    const { fanfare } = await loadBand(params.slug, true, true);
    return { fanfare };
}
