import { Capacitor } from '@capacitor/core';

/** Fires a light haptic tick, a no-op off native platforms. */
export async function tapHaptic(): Promise<void> {
    if (!Capacitor.isNativePlatform()) return;
    try {
        const { Haptics, ImpactStyle } = await import('@capacitor/haptics');
        await Haptics.impact({ style: ImpactStyle.Light });
    } catch {
        // Haptics not available
    }
}
