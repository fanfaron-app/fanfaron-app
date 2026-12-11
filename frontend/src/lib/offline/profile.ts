// The last known profile, kept on the device so the app can start
// authenticated with no network at all. The opaque session token cannot be
// verified client-side, so this is trusted until the server rejects it with a
// 401 on the next online request.
//
// It lives here rather than in the auth store because the offline cache needs
// the user id in it to know whose data it is holding, and reaching that through
// the store would mean importing half the app into the storage layer — see
// `cacheIdentityKnown` in ./identity.

import type { Fanfare, User } from '#lib/stores/auth.ts';

const PROFILE_KEY = 'auth_profile';

export interface StoredProfile {
    user: User;
    fanfares: Fanfare[];
}

/** Remember the profile for the next start. Best-effort. */
export async function saveProfile(
    user: User,
    fanfares: Fanfare[],
): Promise<void> {
    try {
        const { Preferences } = await import('@capacitor/preferences');
        await Preferences.set({
            key: PROFILE_KEY,
            value: JSON.stringify({ user, fanfares }),
        });
    } catch {
        // Never let persistence break auth.
    }
}

/** The profile from the last session, or null. */
export async function loadProfile(): Promise<StoredProfile | null> {
    try {
        const { Preferences } = await import('@capacitor/preferences');
        const { value } = await Preferences.get({ key: PROFILE_KEY });
        return value ? (JSON.parse(value) as StoredProfile) : null;
    } catch {
        return null;
    }
}

/** Forget it, on logout. */
export async function clearProfile(): Promise<void> {
    try {
        const { Preferences } = await import('@capacitor/preferences');
        await Preferences.remove({ key: PROFILE_KEY });
    } catch {
        // Best-effort.
    }
}
