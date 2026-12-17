import { queryOptions } from '@tanstack/svelte-query';
import { apiQuery, qk } from '#lib/query.ts';

/** An announcement next to another in its band. */
export interface AnnouncementNeighbor {
    id: string;
}

/** The announcement just newer or just older than `id` in the band, or null
 *  at the end of the list. Under the band's announcements, so that a new or
 *  deleted announcement refreshes it. */
export function announcementNeighborOptions(
    slug: string,
    id: string,
    direction: 'newer' | 'older',
) {
    return queryOptions({
        queryKey: qk.announcements(slug, { around: id, direction }),
        queryFn: async () => {
            const body = await apiQuery<{ items: AnnouncementNeighbor[] }>(
                `/api/fanfare/${slug}/announcements?around_id=${id}&direction=${direction}&limit=1`,
            );
            return body.items[0] ?? null;
        },
    });
}
