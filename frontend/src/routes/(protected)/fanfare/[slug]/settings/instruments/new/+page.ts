import { requireBoard } from '#lib/route-guards.ts';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ params, parent }) => {
    const { musician } = await parent();
    requireBoard(musician, `/fanfare/${params.slug}/settings/instruments`);
};
