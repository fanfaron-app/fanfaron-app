import { redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import { postAuthDestination } from '#lib/onboarding.ts';
import { auth, currentUser } from '#lib/stores/auth.ts';

export async function load() {
    // The name is copied into the form once: it must be the server's.
    await auth.confirmed();
    const user = get(currentUser);
    // Identity already set: this screen has nothing to ask.
    if (user?.name.trim()) {
        throw redirect(302, postAuthDestination());
    }
}
