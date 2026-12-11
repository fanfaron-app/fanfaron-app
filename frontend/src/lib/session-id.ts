import { Capacitor } from '@capacitor/core';

const KEY = 'session_id';

/** Store session ID persistently on native platforms. */
export async function saveSessionId(id: string): Promise<void> {
    if (!Capacitor.isNativePlatform()) return;
    const { Preferences } = await import('@capacitor/preferences');
    await Preferences.set({ key: KEY, value: id });
}

/** Retrieve stored session ID on native platforms. */
export async function getSessionId(): Promise<string | null> {
    if (!Capacitor.isNativePlatform()) return null;
    const { Preferences } = await import('@capacitor/preferences');
    const { value } = await Preferences.get({ key: KEY });
    return value;
}

/** Remove stored session ID on native platforms. */
export async function clearSessionId(): Promise<void> {
    if (!Capacitor.isNativePlatform()) return;
    const { Preferences } = await import('@capacitor/preferences');
    await Preferences.remove({ key: KEY });
}
