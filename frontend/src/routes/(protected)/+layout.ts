import { redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import { setupAppListeners } from '#lib/capacitor-app.ts';
import { homeHref } from '#lib/nav.ts';
import { registerPush } from '#lib/push.ts';
import { rememberReturnPath, withAddressHash } from '#lib/return-path.ts';
import { auth, currentUser, userFanfares } from '#lib/stores/auth.ts';

/** Whether a path is one of the pages that create a band. */
function isBandCreation(pathname: string): boolean {
    return (
        pathname === '/fanfares/new' ||
        pathname === '/settings/new-band' ||
        pathname.startsWith('/settings/new-band/')
    );
}

export async function load({ url }: { url: URL }) {
    const isAuthenticated = await auth.check();

    if (!isAuthenticated) {
        // The login leads back here, so a link followed while logged out
        // still opens its page.
        rememberReturnPath(withAddressHash(url, new URL(location.href)));
        throw redirect(302, '/');
    }

    // A user without a name has not completed the identity step yet.
    const user = get(currentUser);
    if (user && !user.name.trim() && url.pathname !== '/welcome') {
        throw redirect(302, '/welcome');
    }

    // The band creation pages, for an account that may not create one. Asked
    // again before refusing: the operator may have just allowed it, and the
    // cached answer would keep the page shut until it expires.
    if (
        user &&
        !user.can_create_bands &&
        isBandCreation(url.pathname) &&
        !((await auth.check(true)) && get(currentUser)?.can_create_bands)
    ) {
        throw redirect(
            302,
            homeHref(get(userFanfares).filter((f) => !f.is_pending)),
        );
    }

    if (user) registerPush(user.id);
    setupAppListeners();

    return {};
}
