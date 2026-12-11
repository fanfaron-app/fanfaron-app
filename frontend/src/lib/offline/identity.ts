/**
 * Current user id, used to namespace offline caches so two accounts on the same
 * device never read each other's cached data. Kept out of the auth store so the
 * API and cache layers can read it without importing it — and so the storage
 * layer can settle it on its own, below any page.
 */
import { loadProfile } from './profile';

let userId: string | null = null;
let known = false;
let restoring: Promise<void> | null = null;
// True once the auth store has set the identity. Before that, the id comes
// from the profile saved on the device, which the server may contradict.
let confirmed = false;
// Goes up when a user signs out or another user takes over. Data fetched
// before that may belong to the previous user.
let clears = 0;
// The session check in progress, while no confirmed user is known.
let checking: Promise<void> | null = null;
let checkDone: (() => void) | null = null;

/** The user a write belongs to, taken when the request was sent. */
export interface Owner {
    id: string;
    clears: number;
}

/** Set the user the caches belong to, or null when signed out. */
export function setCacheIdentity(id: string | null): void {
    const otherUser = confirmed && userId !== null && id !== userId;
    if (id === null || otherUser) clears++;
    userId = id;
    known = true;
    confirmed = true;
    sessionCheckEnded();
}

/** Mark the start of a session check. While no confirmed user is known,
 *  responses wait for it. */
export function sessionCheckStarted(): void {
    if (checking || (confirmed && userId !== null)) return;
    checking = new Promise((resolve) => {
        checkDone = resolve;
    });
}

/** Mark the end of a session check, without changing the identity. */
export function sessionCheckEnded(): void {
    checkDone?.();
    checkDone = null;
    checking = null;
}

export function getCacheIdentity(): string {
    return userId ?? 'anon';
}

/**
 * Settle whose caches these are, before anything reads them.
 *
 * The auth store names the identity as soon as it has resolved the session, but
 * a cold start has loads running in parallel and nothing makes them wait for
 * it: measured, the leaf page's load reached the cache first every time, read
 * under "anon", found nothing and reported the piece as unavailable offline
 * while it sat on the device. So the identity resolves itself from the
 * persisted profile rather than depending on being told in time — the same
 * source the auth store falls back to when the network is gone.
 *
 * Awaited from `getDb`, which every namespaced read and write goes through.
 */
export async function cacheIdentityKnown(): Promise<void> {
    if (known) return;
    restoring ??= (async () => {
        const profile = await loadProfile();
        // A real resolution that landed while the profile was being read wins:
        // it comes from the server, this is only the last thing remembered.
        if (!known) userId = profile?.user?.id ?? null;
        known = true;
    })();
    await restoring;
}

/**
 * The user a request's response belongs to. Null keeps it out of the cache.
 *
 * Call it when the request is sent. If the user is not confirmed yet and a
 * session check is running, it waits for the check. On the first start after
 * a sign-in, the response then goes to that user, not to "anon".
 */
export async function requestOwner(): Promise<Owner | null> {
    const clearsAtSend = clears;
    await cacheIdentityKnown();
    if (!confirmed || userId === null) await checking;
    if (clears !== clearsAtSend || userId === null) return null;
    return { id: userId, clears };
}

/** Whether the owner of a request is still the user signed in. */
export function isCurrentOwner(owner: Owner): boolean {
    return owner.clears === clears && owner.id === userId;
}
