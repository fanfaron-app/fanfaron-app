import { auth } from '#lib/stores/auth.ts';

/** Wait for the server's profile: the form copies it once. */
export async function load() {
    await auth.confirmed();
}
