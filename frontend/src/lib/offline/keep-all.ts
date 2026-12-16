/** The preference that keeps a band's library on this device. */
const PREF_PREFIX = 'keepAllOffline:';

/** Whether the keep-all preference is on for a fanfare. */
export async function getKeepAll(slug: string): Promise<boolean> {
    const { Preferences } = await import('@capacitor/preferences');
    const { value } = await Preferences.get({ key: PREF_PREFIX + slug });
    return value === '1';
}

/** Turn the keep-all preference on or off for a fanfare. */
export async function setKeepAll(slug: string, on: boolean): Promise<void> {
    const { Preferences } = await import('@capacitor/preferences');
    if (on) await Preferences.set({ key: PREF_PREFIX + slug, value: '1' });
    else await Preferences.remove({ key: PREF_PREFIX + slug });
}
