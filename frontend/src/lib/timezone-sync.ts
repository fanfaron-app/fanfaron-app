import { patchProfile } from '#lib/profile-patch.ts';

// The account keeps the time zone the app is read in. The server dates the
// notifications in it: an event late in the evening falls on another day
// elsewhere.

let synced = false;

/** The time zone of this device, or null where the browser does not say. */
function deviceTimeZone(): string | null {
    try {
        return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
    } catch {
        return null;
    }
}

/**
 * Give the account this device's time zone when it differs, once per account
 * signed in. The device wins: a musician on tour reads the dates of where
 * they are. A failure is left alone; the next start tries again.
 */
export function syncTimeZone(account: string | null | undefined): void {
    if (synced) return;
    synced = true;
    const here = deviceTimeZone();
    if (!here || here === account) return;
    void patchProfile({ timezone: here });
}

/** Sync again for the next account signed in on this page. */
export function resetTimeZoneSync(): void {
    synced = false;
}
