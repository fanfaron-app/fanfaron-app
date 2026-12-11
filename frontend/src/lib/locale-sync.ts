import { overlaysSettled } from '#lib/close-on-back.svelte.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    getLocale,
    isLocale,
    type Locale,
    setLocale,
} from '#lib/paraglide/runtime.js';
import { patchProfile } from '#lib/profile-patch.ts';
import { toaster } from '#lib/toast.ts';

// The account keeps the language the app is read in. The server writes the
// notifications in it, and a new device opens in it.

/** Marks a language picked while signed out, for the account signed in next. */
const PICKED_KEY = 'fanfaron-locale-picked';

let synced = false;

/** Save a language on the account. False when the server did not take it. */
function saveLocale(locale: string): Promise<boolean> {
    return patchProfile({ locale });
}

/** Whether a language was picked on this tab before signing in, and forget it. */
function takePickedBeforeSignIn(): boolean {
    try {
        const picked = sessionStorage.getItem(PICKED_KEY) !== null;
        sessionStorage.removeItem(PICKED_KEY);
        return picked;
    } catch {
        return false;
    }
}

/**
 * Bring the account and this device to the same language, once per account
 * signed in, when it is first read from the server.
 *
 * The account takes the language shown here when it has none yet, or when the
 * reader picked one just before signing in. Otherwise the device takes the
 * account's. It does not reload: before the first render, the app is drawn in
 * that language; later, as during a sign-in, the next pages are.
 */
export function syncLocale(account: string | null | undefined): void {
    if (synced) return;
    synced = true;
    const shown = getLocale();
    if (takePickedBeforeSignIn() || !account) {
        if (account !== shown) void saveLocale(shown);
        return;
    }
    if (isLocale(account) && account !== shown) {
        setLocale(account, { reload: false });
    }
}

/** Sync again for the next account signed in on this page. */
export function resetLocaleSync(): void {
    synced = false;
}

/**
 * Switch to the language the reader picked. When they are signed in, it is
 * kept on the account first, so that their other devices and their
 * notifications follow: a language the account did not take would be put
 * back at the next start, so the app does not switch then.
 */
export async function chooseLocale(
    locale: Locale,
    signedIn: boolean,
): Promise<boolean> {
    if (signedIn) {
        if (blockedOffline()) return false;
        if (!(await saveLocale(locale))) {
            toaster.error({ description: m.profile_failedToSave() });
            return false;
        }
    } else {
        try {
            sessionStorage.setItem(PICKED_KEY, locale);
        } catch {
            // Storage blocked: the account's language will win at sign-in.
        }
    }
    // Paraglide only reloads when the stored language differs from the new
    // one. Another tab may have stored it already, while this page still
    // shows the old one. So reload here.
    setLocale(locale, { reload: false });
    // The language sheet just closed, and going back over its history entry
    // would cancel the reload. Reload once that is done.
    await overlaysSettled();
    location.reload();
    return true;
}
