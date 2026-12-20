import { requireBoard, requireFeature } from '#lib/route-guards.ts';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ params, parent }) => {
    const { fanfare, musician } = await parent();
    const settingsHref = `/fanfare/${params.slug}/settings`;
    requireFeature(fanfare, 'expenses', settingsHref);
    requireBoard(musician, `${settingsHref}/expense-categories`);
};
