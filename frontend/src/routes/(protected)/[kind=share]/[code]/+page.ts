import { error, redirect } from '@sveltejs/kit';
import { apiFetch } from '#lib/api.ts';

/** A short link: the page it leads to, for a member of its band. Anyone else,
 *  and a link to something gone, gets the page that does not exist. */
export async function load({
    params,
}: {
    params: { kind: string; code: string };
}) {
    let response: Response;
    try {
        response = await apiFetch(
            `/api/share-links/${params.kind}/${encodeURIComponent(params.code)}`,
        );
    } catch {
        throw error(503, 'offline');
    }
    if (response.status === 404) throw error(404, 'Not found');
    // A failure of the server is not a dead link: the error page offers to
    // try again.
    if (!response.ok) throw error(response.status, 'Server error');
    const { path } = (await response.json()) as { path: string };
    throw redirect(302, path);
}
