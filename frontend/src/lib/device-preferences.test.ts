import { beforeEach, expect, it, vi } from 'vitest';
import {
    getPreference,
    removePreference,
    setPreference,
} from './device-preferences.ts';

const native = vi.hoisted(() => ({ on: false }));
const plugin = vi.hoisted(() => ({
    get: vi.fn(async () => ({ value: 'from the app' })),
    set: vi.fn(async () => {}),
    remove: vi.fn(async () => {}),
}));

vi.mock('@capacitor/core', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@capacitor/core')>()),
    Capacitor: { isNativePlatform: () => native.on },
}));
vi.mock('@capacitor/preferences', () => ({ Preferences: plugin }));

let stored: Map<string, string>;

beforeEach(() => {
    native.on = false;
    vi.clearAllMocks();
    stored = new Map();
    const storage = {
        getItem: (key: string) => stored.get(key) ?? null,
        setItem: (key: string, value: string) => stored.set(key, value),
        removeItem: (key: string) => stored.delete(key),
    };
    vi.stubGlobal('localStorage', storage);
    vi.stubGlobal('window', { localStorage: storage });
});

it('reads on the web the values of the real web plugin', async () => {
    const { PreferencesWeb } = await import(
        '@capacitor/preferences/dist/esm/web.js'
    );
    await new PreferencesWeb().set({ key: 'auth_profile', value: 'kept' });
    expect(await getPreference('auth_profile')).toBe('kept');
});

it('reads on the web what the Preferences plugin wrote there', async () => {
    stored.set('CapacitorStorage.auth_profile', '{"user":{}}');
    expect(await getPreference('auth_profile')).toBe('{"user":{}}');
    expect(await getPreference('other')).toBeNull();
    expect(plugin.get).not.toHaveBeenCalled();
});

it('writes and forgets on the web where the plugin would', async () => {
    await setPreference('keepAllOffline:band', '1');
    expect(stored.get('CapacitorStorage.keepAllOffline:band')).toBe('1');
    await removePreference('keepAllOffline:band');
    expect(stored.size).toBe(0);
    expect(plugin.set).not.toHaveBeenCalled();
    expect(plugin.remove).not.toHaveBeenCalled();
});

it('goes through the plugin in the app', async () => {
    native.on = true;
    expect(await getPreference('auth_profile')).toBe('from the app');
    await setPreference('auth_profile', 'x');
    await removePreference('auth_profile');
    expect(plugin.get).toHaveBeenCalledWith({ key: 'auth_profile' });
    expect(plugin.set).toHaveBeenCalledWith({
        key: 'auth_profile',
        value: 'x',
    });
    expect(plugin.remove).toHaveBeenCalledWith({ key: 'auth_profile' });
    expect(stored.size).toBe(0);
});
