import { auth } from '#lib/stores/auth.ts';
import { refreshAll } from '$app/navigation';

/** Reload what the shell draws from the account and from the loads, after a
 *  change to one's own place in a band: the menus, the navigation and the
 *  pages read the role from there. */
export async function refreshMembership(): Promise<void> {
    await auth.check(true);
    await refreshAll();
}
