import { redirect } from '@sveltejs/kit';
import type { PageLoad } from './$types';

/** Send an old profile address to the same page of the settings menu: the
 *  profile became part of it, and a PWA in cache or an installed app still
 *  links to the old addresses. */
export const load: PageLoad = ({ params, url }) => {
    const rest = params.rest ? `/${params.rest}` : '';
    redirect(308, `/settings${rest}${url.search}`);
};
