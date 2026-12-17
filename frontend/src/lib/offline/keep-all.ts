import {
    getPreference,
    removePreference,
    setPreference,
} from '#lib/device-preferences.ts';

/** The preference that keeps a band's library on this device. */
const PREF_PREFIX = 'keepAllOffline:';

/** Whether the keep-all preference is on for a fanfare. */
export async function getKeepAll(slug: string): Promise<boolean> {
    return (await getPreference(PREF_PREFIX + slug)) === '1';
}

/** Turn the keep-all preference on or off for a fanfare. */
export async function setKeepAll(slug: string, on: boolean): Promise<void> {
    if (on) await setPreference(PREF_PREFIX + slug, '1');
    else await removePreference(PREF_PREFIX + slug);
}
