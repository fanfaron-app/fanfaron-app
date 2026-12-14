// Shared onboarding navigation. A pending invitation link (stored while the user
// authenticates) takes priority, then the page asked for while logged out;
// otherwise the user goes to their bands or to band creation. The identity screen (empty name) is enforced by the protected
// layout guard, so callers here only decide where to go once identity is set.

import { get } from 'svelte/store';
import { JOIN_TOKEN_KEY } from '#lib/invitation.ts';
import { homeHref, type ScopeBand } from '#lib/nav.ts';
import { takeReturnPath } from '#lib/return-path.ts';
import { currentUser, userFanfares } from '#lib/stores/auth.ts';

/** Whether the account has no band yet. Neither the demo nor an invitation
 *  counts. Such an account is asked how to start, on /start, which shows its
 *  invitations. */
export function hasNoBand(
    fanfares: (ScopeBand & { is_pending: boolean })[],
): boolean {
    return !fanfares.some((f) => !f.is_pending && !f.is_demo);
}

/** Destination once the user is authenticated and has a name. A user with no
 *  band yet is asked how to start: answer an invitation, create a band,
 *  explore the demo band, or wait for an invitation. */
export function postAuthDestination(): string {
    // Read first, so that it is forgotten even when the invitation wins.
    const kept = takeReturnPath(get(currentUser)?.id);
    const token = sessionStorage.getItem(JOIN_TOKEN_KEY);
    if (token) return `/join/${token}`;
    if (kept) return kept;
    const all = get(userFanfares);
    if (hasNoBand(all)) return '/start';
    return homeHref(all.filter((f) => !f.is_pending));
}
