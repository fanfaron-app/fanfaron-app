import { redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import { homeHref } from '#lib/nav.ts';
import { prefetchHome } from '#lib/prefetch.ts';
import { auth, userFanfares } from '#lib/stores/auth.ts';

export async function load() {
    // The app opens here: the home page starts loading beside the session
    // check, rather than after the redirect.
    void prefetchHome();
    const isAuthenticated = await auth.check();

    if (isAuthenticated) {
        const active = get(userFanfares).filter((f) => !f.is_pending);
        throw redirect(302, homeHref(active));
    }
}
