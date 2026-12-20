import { requireBoard } from '#lib/route-guards.ts';
import type { PageLoad } from './$types';

// Only the board edits an announcement: the API refuses everyone else. Not
// run again when the band's context changes: the page loads nothing here.
export const load: PageLoad = async ({ params, parent, untrack }) => {
    const { musician } = await untrack(() => parent());
    requireBoard(
        musician,
        `/fanfare/${params.slug}/announcements/${params.announcementId}`,
    );
};
