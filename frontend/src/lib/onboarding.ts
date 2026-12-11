// Shared onboarding navigation. A pending invitation link (stored while the user
// authenticates) takes priority, then the page asked for while logged out;
// otherwise the user goes to their bands or to band creation. The identity screen (empty name) is enforced by the protected
// layout guard, so callers here only decide where to go once identity is set.

import { get } from 'svelte/store';
import { JOIN_TOKEN_KEY } from '#lib/invitation.ts';
import { homeHref, inAggregate, type ScopeBand } from '#lib/nav.ts';
import { takeReturnPath } from '#lib/return-path.ts';
import { currentUser, userFanfares } from '#lib/stores/auth.ts';

/** Whether the account has no band yet: no band of its own and no invitation.
 *  The demo does not count. Such an account is asked how to start, on /start. */
export function hasNoBand(
    fanfares: (ScopeBand & { is_pending: boolean })[],
): boolean {
    return !fanfares.some((f) => inAggregate(f) || f.is_pending);
}

/** Destination once the user is authenticated and has a name. A user with only
 *  pending invitations still goes home (the feed carries those invitations).
 *  A user with no band yet is asked how to start: create one, explore the demo
 *  band, or wait for an invitation. */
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
