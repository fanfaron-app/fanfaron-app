import { redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import { hasNoBand, postAuthDestination } from '#lib/onboarding.ts';
import { auth, userFanfares } from '#lib/stores/auth.ts';

/** The home of an account with no band yet: answer its invitations, create a
 *  band, explore the demo, or wait for an invitation. Anyone else goes where
 *  they would have gone. */
export async function load() {
    await auth.check();
    if (!hasNoBand(get(userFanfares))) {
        throw redirect(302, postAuthDestination());
    }
}
