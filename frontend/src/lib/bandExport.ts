import { queryOptions } from '@tanstack/svelte-query';
import { apiQuery, qk } from '#lib/query.ts';

export type BandExportStatus = 'preparing' | 'ready' | 'failed' | 'expired';

/** The band's last export, as the board sees it. */
export interface BandExport {
    status: BandExportStatus;
    created_at: string;
    ready_at: string | null;
    /** When the archive is deleted. */
    expires_at: string | null;
    /** The archive's size in bytes, once ready. */
    size: number | null;
    /** Where to download the archive, while it is ready. Signed for a few
     *  hours: read the export again rather than keeping it. */
    url: string | null;
}

/** How often the page asks again while the archive is being prepared. */
const PREPARING_POLL_MS = 5000;

/** The API path of the band's export. */
export function bandExportPath(slug: string): string {
    return `/api/fanfare/${slug}/export`;
}

/** The band's last export, or null. Asked again while it is being prepared,
 *  so the page shows the download as soon as the archive is ready. */
export function bandExportOptions(slug: string) {
    return queryOptions({
        queryKey: qk.bandExport(slug),
        queryFn: () => apiQuery<BandExport | null>(bandExportPath(slug)),
        staleTime: 0,
        refetchInterval: (query) =>
            query.state.data?.status === 'preparing'
                ? PREPARING_POLL_MS
                : false,
    });
}
