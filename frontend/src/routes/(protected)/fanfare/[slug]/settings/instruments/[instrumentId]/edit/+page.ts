import { requireBoard, requireFeature } from '#lib/route-guards.ts';
import type { PageLoad } from './$types';

// The minimum required is all this page sets, so a band with playability off
// is sent back to the list rather than shown a form the server would reject.
export const load: PageLoad = async ({ params, parent }) => {
    const { fanfare, musician } = await parent();
    const instrumentsHref = `/fanfare/${params.slug}/settings/instruments`;
    requireFeature(fanfare, 'playability', instrumentsHref);
    requireBoard(musician, instrumentsHref);
};
