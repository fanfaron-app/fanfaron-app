import { error, redirect } from '@sveltejs/kit';
import { ApiError, apiQuery, fetchServerFirst, qk } from '#lib/query.ts';

/** A short link: the page it leads to, for a member of its band. Anyone else,
 *  and a link to something gone, gets the page that does not exist. A link
 *  opened before still leads there offline. */
export async function load({
    params,
}: {
    params: { kind: string; code: string };
}) {
    let path: string;
    try {
        ({ path } = await fetchServerFirst({
            queryKey: qk.shareLink(params.kind, params.code),
            queryFn: () =>
                apiQuery<{ path: string }>(
                    `/api/share-links/${params.kind}/${encodeURIComponent(params.code)}`,
                ),
        }));
    } catch (err) {
        if (!(err instanceof ApiError)) throw error(503, 'offline');
        if (err.status === 404) throw error(404, 'Not found');
        // A failure of the server is not a dead link: the error page offers to
        // try again.
        throw error(err.status, 'Server error');
    }
    throw redirect(302, path);
}
