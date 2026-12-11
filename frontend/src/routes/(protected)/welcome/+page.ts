import { redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import { postAuthDestination } from '#lib/onboarding.ts';
import { auth, currentUser } from '#lib/stores/auth.ts';

export async function load() {
    await auth.check();
    const user = get(currentUser);
    // Identity already set: this screen has nothing to ask.
    if (user?.name.trim()) {
        throw redirect(302, postAuthDestination());
    }
}
