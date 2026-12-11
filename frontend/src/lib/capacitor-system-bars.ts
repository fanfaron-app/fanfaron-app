import { Capacitor } from '@capacitor/core';
import { isDarkTheme, THEME_CHANGE } from '#lib/theme.ts';

let initialized = false;

/** Sync the system bars style with the theme the app shows. */
export async function setupSystemBars(): Promise<void> {
    if (initialized || !Capacitor.isNativePlatform()) return;
    initialized = true;

    try {
        const { SystemBars, SystemBarsStyle } = await import('@capacitor/core');

        /** Light or dark bars, matching the theme on screen. */
        function applyStyle() {
            SystemBars.setStyle({
                style: isDarkTheme()
                    ? SystemBarsStyle.Dark
                    : SystemBarsStyle.Light,
            });
        }

        applyStyle();

        window
            .matchMedia('(prefers-color-scheme: dark)')
            .addEventListener('change', applyStyle);
        window.addEventListener(THEME_CHANGE, applyStyle);

        window.addEventListener('statusTap', () => {
            window.scrollTo({ top: 0, behavior: 'smooth' });
        });
    } catch (error) {
        console.debug('Capacitor SystemBars setup failed:', error);
    }
}
