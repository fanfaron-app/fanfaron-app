import { Capacitor } from '@capacitor/core';
import { focusManager } from '@tanstack/svelte-query';
import { get } from 'svelte/store';
import * as m from '#lib/paraglide/messages.js';
import { auth } from '#lib/stores/auth.ts';
import { badges } from '#lib/stores/badges.ts';
import { offline } from '#lib/stores/network.ts';
import { toaster } from '#lib/toast.ts';

let initialized = false;
let lastBackPress = 0;

const BACK_EXIT_DELAY = 2000;

const resumeHandlers = new Set<() => void>();

/**
 * Run `handler` every time the app comes back to the foreground, and return the
 * way to stop.
 *
 * Its reason for existing is the work that gets cut off when a phone is put
 * away mid-task — an offline sync above all, which on a bad link needs several
 * goes and used to get one. Coming back to the app is the moment the user is
 * demonstrably there and the radio is demonstrably on.
 */
export function onAppResume(handler: () => void): () => void {
    resumeHandlers.add(handler);
    return () => {
        resumeHandlers.delete(handler);
    };
}

const backHandlers = new Set<() => boolean>();

/**
 * Let `handler` answer the Android back button first, and return the way to
 * stop. It returns true when it took the press, such as an open search that
 * closes, as MD3 asks; the app then neither goes back nor offers to exit.
 */
export function onBackButton(handler: () => boolean): () => void {
    backHandlers.add(handler);
    return () => {
        backHandlers.delete(handler);
    };
}

function fireResume(): void {
    for (const handler of resumeHandlers) handler();
}

/** How long the account and the badges stay fresh, as the queries do. */
const ACCOUNT_FRESH_MS = 30_000;
let accountReadAt = 0;

/** Re-read the account (its bands and roles) and the badge counts when
 *  coming back to the app, at most once per freshness window: switching tabs
 *  back and forth on a computer must not ask each time. Offline, nothing was
 *  read, so the next return tries again. */
export async function refreshAccountOnResume(now = Date.now()): Promise<void> {
    if (now - accountReadAt < ACCOUNT_FRESH_MS) return;
    accountReadAt = now;
    void badges.refresh();
    await auth.check(true);
    if (get(offline)) accountReadAt = 0;
}

/** Set up Capacitor App listeners for back button and lifecycle. */
export async function setupAppListeners(): Promise<void> {
    if (initialized) return;
    initialized = true;

    // The account and the badges were just read by the app's first load,
    // unless it started offline and read them from the device.
    accountReadAt = get(offline) ? 0 : Date.now();
    onAppResume(() => void refreshAccountOnResume());

    // A browser tab has no lifecycle, but coming back to it is the same moment
    // for anything registered above, so the web gets the closest equivalent
    // rather than nothing. The listeners below are native-only on purpose:
    // there is no back button to intercept and no app to exit.
    if (!Capacitor.isNativePlatform()) {
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'visible') fireResume();
        });
        return;
    }

    try {
        const { App } = await import('@capacitor/app');

        App.addListener('backButton', ({ canGoBack }) => {
            for (const handler of backHandlers) {
                if (handler()) return;
            }
            if (canGoBack) {
                window.history.back();
            } else {
                const now = Date.now();
                if (now - lastBackPress < BACK_EXIT_DELAY) {
                    App.exitApp();
                } else {
                    lastBackPress = now;
                    toaster.info({ description: m.common_pressBackToExit() });
                }
            }
        });

        App.addListener('appStateChange', ({ isActive }) => {
            if (isActive) fireResume();
        });

        // The queries refresh when the app becomes active again (TanStack's
        // recipe for mobile apps), rather than relying on the WebView to
        // report the page hidden and visible again. Only the return is
        // reported, never the leaving: Android pauses the app for a mere
        // dialog (the notification permission, the file picker), and a query
        // out of focus holds its retries until focus returns. Focus goes
        // off and on in the same tick, which is the change TanStack refetches
        // on.
        focusManager.setEventListener((setFocused) => {
            const listener = App.addListener(
                'appStateChange',
                ({ isActive }) => {
                    if (!isActive) return;
                    setFocused(false);
                    setFocused(true);
                },
            );
            return () => {
                void listener.then((handle) => handle.remove());
            };
        });
    } catch (error) {
        console.debug('Capacitor App listeners setup failed:', error);
    }
}
