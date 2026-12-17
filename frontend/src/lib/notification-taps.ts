import { Capacitor } from '@capacitor/core';
import { NOTIFICATION_TAP, notificationLink } from '#lib/notification-link.ts';
import { goto } from '$app/navigation';

let initialized = false;

/** Open the page a tapped notification is about, if it has one. */
function openLink(value: unknown): void {
    const link = notificationLink(value);
    if (link) void goto(link);
}

/** Open the page of a tapped notification. On the web, the service worker
 *  sends it to the window it brings forward. In the Android app, the push
 *  plugin hands it over. Set up from the root layout. */
export async function setupNotificationTaps(): Promise<void> {
    if (initialized) return;
    initialized = true;
    if ('serviceWorker' in navigator) {
        navigator.serviceWorker.addEventListener('message', ({ data }) => {
            if (data?.type === NOTIFICATION_TAP) openLink(data.link);
        });
    }
    if (!Capacitor.isNativePlatform()) return;
    try {
        const { PushNotifications } = await import(
            '@capacitor/push-notifications'
        );
        // A tap that starts the app comes this way too: the plugin keeps the
        // event until a listener is added.
        await PushNotifications.addListener(
            'pushNotificationActionPerformed',
            ({ notification }) => openLink(notification.data?.link),
        );
    } catch (error) {
        console.debug('Notification taps setup failed:', error);
    }
}
