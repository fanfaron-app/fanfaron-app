import { Capacitor } from '@capacitor/core';
import { apiFetch } from '#lib/api.ts';

/** How the server reaches the device, as the API names it. */
type PushTransport = 'FCM' | 'WEB_PUSH';

/** The device token, once the platform gave it. */
let device: { transport: PushTransport; token: string } | null = null;

/** The signed-in user the device should get the notifications of. */
let wantedFor: string | null = null;

/** The user the server holds the device token for, after a successful POST. */
let sentFor: string | null = null;

/** Whether this launch already showed the permission prompt. Asking again on
 *  every page would show it again after a refusal. */
let askedPermission = false;

/** The registration under way, so that a page change does not start another. */
let registering: Promise<void> | null = null;

/** The POSTs of the token, one after the other. */
let sending: Promise<void> = Promise.resolve();

/** The removal of the device token, which a new registration waits for:
 *  started before it ends, the registration would get the dying token. */
let forgetting: Promise<void> = Promise.resolve();

/** The Android listeners, added once: the plugin keeps every listener. */
let listening: Promise<void> | null = null;

/** Whether the app runs as the Android APK. */
function isAndroidApp(): boolean {
    return (
        Capacitor.isNativePlatform() && Capacitor.getPlatform() === 'android'
    );
}

/** Whether the browser can receive Web Push. */
function hasWebPush(): boolean {
    return 'serviceWorker' in navigator && 'PushManager' in window;
}

/**
 * Register the device for the notifications of a user. Called on every page of
 * the signed-in area: it does nothing once the server holds the token, and
 * tries again after a failure.
 * - Android (Capacitor): Uses @capacitor/push-notifications for FCM tokens.
 * - Web: Uses the W3C Push API with VAPID keys.
 * - Unsupported platforms: silently returns.
 */
export function registerPush(userId: string): Promise<void> {
    wantedFor = userId;
    if (sentFor === userId) return Promise.resolve();
    registering ??= (async () => {
        try {
            await forgetting;
            if (isAndroidApp()) {
                await registerCapacitorPush();
            } else if (hasWebPush()) {
                await registerWebPush();
            }
        } catch (error) {
            console.debug('Push registration failed:', error);
        } finally {
            registering = null;
        }
    })();
    return registering;
}

/** Remove the device token from the server, before the logout, while the
 *  session still allows it. Does not wait for a registration under way: on
 *  the web it can wait forever (service worker, permission prompt). Once
 *  wantedFor is cleared, its token is no longer sent. */
export async function unsubscribePush(): Promise<void> {
    wantedFor = null;
    await sending;
    sentFor = null;
    if (!device) return;
    try {
        await apiFetch('/api/push/subscribe', {
            method: 'DELETE',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: device.token }),
        });
    } catch (error) {
        console.debug('Push unsubscription failed:', error);
    }
}

/** Drop the device token on the device itself, when the session ends. Needs
 *  no session: the next notification sent to the old token fails, and the
 *  server then deletes it. This covers an expired session, where the server
 *  cannot be told. */
export function forgetPush(): Promise<void> {
    wantedFor = null;
    sentFor = null;
    device = null;
    forgetting = removeDeviceToken();
    return forgetting;
}

/** Delete the token of the device on the platform. */
async function removeDeviceToken(): Promise<void> {
    try {
        if (isAndroidApp()) {
            const { PushNotifications } = await import(
                '@capacitor/push-notifications'
            );
            await PushNotifications.unregister();
        } else if (hasWebPush()) {
            const registration =
                await navigator.serviceWorker.getRegistration();
            const subscription =
                await registration?.pushManager.getSubscription();
            await subscription?.unsubscribe();
        }
    } catch (error) {
        console.debug('Push token removal failed:', error);
    }
}

/** Keep the device token, and send it to the server for the signed-in user. */
function useToken(transport: PushTransport, token: string): Promise<void> {
    if (device?.token !== token) sentFor = null;
    device = { transport, token };
    sending = sending.then(sendToken);
    return sending;
}

/** POST the device token, unless the server already has it for this user. */
async function sendToken(): Promise<void> {
    const user = wantedFor;
    const sent = device;
    if (!sent || !user || sentFor === user) return;
    try {
        const response = await apiFetch('/api/push/subscribe', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(sent),
        });
        if (response.ok && device?.token === sent.token) sentFor = user;
    } catch (error) {
        console.debug('Push subscription failed:', error);
    }
}

/** Ask for the token of the Android app. It arrives through the
 *  'registration' listener. */
async function registerCapacitorPush(): Promise<void> {
    const { PushNotifications } = await import('@capacitor/push-notifications');

    // Listeners first, then register() — the order the plugin documents, because
    // the token can land before register() returns. Reversed, logcat shows
    // "No listeners found for event registration" and delivery survives only
    // because the plugin retains that event and replays it to the first listener
    // to show up. Do not "tidy" register() back to the top.
    // A refreshed token (onNewToken) comes through the same listener.
    listening ??= Promise.all([
        PushNotifications.addListener('registration', ({ value }) =>
            useToken('FCM', value),
        ),
        PushNotifications.addListener('registrationError', (error) => {
            console.debug('Push registration error:', error);
        }),
    ]).then(
        () => {},
        (error: unknown) => {
            listening = null;
            throw error;
        },
    );
    await listening;

    let { receive } = await PushNotifications.checkPermissions();
    if (receive !== 'granted' && receive !== 'denied' && !askedPermission) {
        askedPermission = true;
        ({ receive } = await PushNotifications.requestPermissions());
    }
    if (receive !== 'granted') return;

    await PushNotifications.register();
}

/** Subscribe the browser to Web Push and send the subscription. */
async function registerWebPush(): Promise<void> {
    // Waits for the registration the root layout asked for rather than making
    // one: two registrations at the same scope replace each other, so the push
    // handlers and the offline shell have to live in the same worker.
    const registration = await navigator.serviceWorker.ready;

    const existing = await registration.pushManager.getSubscription();
    if (existing) {
        await useToken('WEB_PUSH', JSON.stringify(existing.toJSON()));
        return;
    }

    // subscribe() shows the permission prompt.
    if (Notification.permission === 'denied') return;
    if (Notification.permission === 'default' && askedPermission) return;

    const response = await apiFetch('/api/push/vapid-key');
    if (!response.ok) {
        return;
    }

    const { vapid_public_key } = await response.json();
    const applicationServerKey = urlBase64ToUint8Array(vapid_public_key);

    askedPermission = true;
    const subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: applicationServerKey.buffer as ArrayBuffer,
    });

    await useToken('WEB_PUSH', JSON.stringify(subscription.toJSON()));
}

/** Decode the base64url VAPID key the browser wants as bytes. */
function urlBase64ToUint8Array(base64String: string): Uint8Array {
    const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding)
        .replace(/-/g, '+')
        .replace(/_/g, '/');
    const rawData = atob(base64);
    const outputArray = new Uint8Array(rawData.length);
    for (let i = 0; i < rawData.length; ++i) {
        outputArray[i] = rawData.charCodeAt(i);
    }
    return outputArray;
}
