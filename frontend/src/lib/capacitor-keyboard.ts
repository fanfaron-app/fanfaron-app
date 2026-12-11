import { Capacitor } from '@capacitor/core';

let initialized = false;

/** Set up keyboard listeners to expose keyboard height as a CSS variable. */
export async function setupKeyboardListeners(): Promise<void> {
    if (initialized || !Capacitor.isNativePlatform()) return;
    initialized = true;

    try {
        const { Keyboard } = await import('@capacitor/keyboard');

        Keyboard.addListener('keyboardWillShow', (info) => {
            document.documentElement.style.setProperty(
                '--keyboard-height',
                `${info.keyboardHeight}px`,
            );
        });

        Keyboard.addListener('keyboardWillHide', () => {
            document.documentElement.style.setProperty(
                '--keyboard-height',
                '0px',
            );
        });
    } catch (error) {
        console.debug('Capacitor Keyboard setup failed:', error);
    }
}
