import { Capacitor } from '@capacitor/core';

// On the web, Capacitor's Preferences plugin keeps its values in localStorage
// under this prefix. Reading them there directly gives the same values without
// the two files the plugin loads on first use: two round trips before the
// first visit can ask who is signed in.
const WEB_PREFIX = 'CapacitorStorage.';

/** A value kept on this device, or null. */
export async function getPreference(key: string): Promise<string | null> {
    if (!Capacitor.isNativePlatform()) {
        return localStorage.getItem(WEB_PREFIX + key);
    }
    const { Preferences } = await import('@capacitor/preferences');
    const { value } = await Preferences.get({ key });
    return value;
}

/** Keep a value on this device. */
export async function setPreference(key: string, value: string): Promise<void> {
    if (!Capacitor.isNativePlatform()) {
        localStorage.setItem(WEB_PREFIX + key, value);
        return;
    }
    const { Preferences } = await import('@capacitor/preferences');
    await Preferences.set({ key, value });
}

/** Forget a value kept on this device. */
export async function removePreference(key: string): Promise<void> {
    if (!Capacitor.isNativePlatform()) {
        localStorage.removeItem(WEB_PREFIX + key);
        return;
    }
    const { Preferences } = await import('@capacitor/preferences');
    await Preferences.remove({ key });
}
