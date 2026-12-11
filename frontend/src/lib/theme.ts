/** The light or dark theme, chosen per device. "auto" follows the system. */

export type ThemeMode = 'auto' | 'light' | 'dark';

export const THEME_MODES: readonly ThemeMode[] = ['auto', 'light', 'dark'];

/** Same key as static/theme.js, which applies the choice before the first paint. */
export const THEME_STORAGE_KEY = 'theme-mode';

/** Sent on window after the user picks another mode. */
export const THEME_CHANGE = 'themechange';

/** The mode a stored value stands for: anything unknown means "auto". */
export function parseThemeMode(raw: string | null): ThemeMode {
    return raw === 'light' || raw === 'dark' ? raw : 'auto';
}

/** The mode chosen on this device. */
export function getThemeMode(): ThemeMode {
    try {
        return parseThemeMode(localStorage.getItem(THEME_STORAGE_KEY));
    } catch {
        return 'auto';
    }
}

/** Apply a mode now and keep it on this device. */
export function setThemeMode(mode: ThemeMode): void {
    try {
        if (mode === 'auto') localStorage.removeItem(THEME_STORAGE_KEY);
        else localStorage.setItem(THEME_STORAGE_KEY, mode);
    } catch {
        // Storage blocked: the choice still holds until the page reloads.
    }
    applyThemeMode(mode);
}

/** Show a mode on this page, and tell whoever follows the theme. */
function applyThemeMode(mode: ThemeMode): void {
    const root = document.documentElement;
    if (mode === 'auto') delete root.dataset.mode;
    else root.dataset.mode = mode;
    window.dispatchEvent(new Event(THEME_CHANGE));
}

/** Follow a mode picked in another tab or window; returns the cleanup. */
export function followOtherTabsTheme(): () => void {
    const onStorage = (event: StorageEvent) => {
        // A null key means the whole storage was cleared.
        if (event.key !== THEME_STORAGE_KEY && event.key !== null) return;
        applyThemeMode(getThemeMode());
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
}

/** Whether the page shows the dark theme right now. */
export function isDarkTheme(): boolean {
    const forced = document.documentElement.dataset.mode;
    if (forced) return forced === 'dark';
    return window.matchMedia('(prefers-color-scheme: dark)').matches;
}
