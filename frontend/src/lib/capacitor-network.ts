import { Capacitor } from '@capacitor/core';

export type ConnectionType = 'wifi' | 'cellular' | 'none' | 'unknown';

/** Current connection type. Always 'unknown' on the web (no reliable API). */
export async function getConnectionType(): Promise<ConnectionType> {
    if (!Capacitor.isNativePlatform()) return 'unknown';
    try {
        const { Network } = await import('@capacitor/network');
        const status = await Network.getStatus();
        return status.connectionType as ConnectionType;
    } catch {
        return 'unknown';
    }
}

let initialized = false;
let _onStatusChange: ((connected: boolean) => void) | null = null;

/** Set up network status listener (native via Capacitor, web via window events). */
export async function setupNetworkListener(
    onStatusChange: (connected: boolean) => void,
): Promise<void> {
    if (initialized) return;
    initialized = true;
    _onStatusChange = onStatusChange;

    if (!Capacitor.isNativePlatform()) {
        // Trust the event direction rather than re-reading navigator.onLine,
        // which lags and isn't updated by some automation/test environments.
        window.addEventListener('online', () => _onStatusChange?.(true));
        window.addEventListener('offline', () => _onStatusChange?.(false));
        if (!navigator.onLine) onStatusChange(false);
        return;
    }

    try {
        const { Network } = await import('@capacitor/network');

        const status = await Network.getStatus();
        if (!status.connected) {
            onStatusChange(false);
        }

        Network.addListener('networkStatusChange', (s) => {
            _onStatusChange?.(s.connected);
        });
    } catch (error) {
        console.debug('Capacitor Network setup failed:', error);
    }
}
