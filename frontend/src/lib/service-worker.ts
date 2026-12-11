import { Capacitor } from '@capacitor/core';
import * as Sentry from '@sentry/sveltekit';
import { get } from 'svelte/store';
import * as m from '#lib/paraglide/messages.js';
import { maintenance, offline } from '#lib/stores/network.ts';
import { toaster } from '#lib/toast.ts';

let updateRequested = false;
let started = false;

// Set once the worker is registered. Never set in the packaged app.
let registration: ServiceWorkerRegistration | undefined;

/** Register the service worker, and offer a reload when a deployment lands. */
export function registerServiceWorker(): void {
    // The packaged app serves its own bundle from inside the WebView, so it
    // already starts without a network and has nothing to gain here. Web only,
    // which is also why `kit.serviceWorker.register` is off: SvelteKit's own
    // registration is an inline script in the shell, and the shell is what the
    // WebView loads.
    if (Capacitor.isNativePlatform() || !('serviceWorker' in navigator)) {
        return;
    }
    // Once per page: a layout mounted again, as in development, would add
    // listeners and offer each update twice.
    if (started) return;
    started = true;

    // Reload once the new worker is actually in charge, not when the button is
    // clicked: activation is asynchronous, and a reload that beats it is served
    // by the outgoing worker and changes nothing.
    //
    // Gated on the click rather than on there having been a previous worker,
    // because this event also fires when a worker takes over a page it did not
    // load — reloading on that would be a reload nobody asked for, and one flag
    // away from a loop.
    navigator.serviceWorker.addEventListener('controllerchange', () => {
        if (!updateRequested) {
            return;
        }
        updateRequested = false;
        window.location.reload();
    });

    // Once the page has loaded, so that the worker's precache does not compete
    // with what the page needs first.
    if (document.readyState === 'complete') register();
    else window.addEventListener('load', register, { once: true });
}

/** Register the worker, then follow its updates. */
function register(): void {
    navigator.serviceWorker.register('/service-worker.js').then((found) => {
        registration = found;
        watchForUpdates(found);
    }, reportFailure);
}

/** Offer the reload each time a new worker has installed and waits.
 *
 * Each deployment found in the same session is offered, not only the first. */
function watchForUpdates(found: ServiceWorkerRegistration): void {
    if (found.waiting) offerReload();
    // The browser may have found it while the page loaded, before this ran.
    if (found.installing) offerOnceInstalled(found, found.installing);
    found.addEventListener('updatefound', () => {
        if (found.installing) offerOnceInstalled(found, found.installing);
    });
}

/** Offer the reload when this new worker has installed, unless it is the
 *  first one: with no active worker, there is nothing to update. */
function offerOnceInstalled(
    found: ServiceWorkerRegistration,
    worker: ServiceWorker,
): void {
    worker.addEventListener('statechange', () => {
        if (worker.state === 'installed' && found.active) offerReload();
    });
}

/** Tell the user a new version is ready, with a button to reload into it. */
function offerReload(): void {
    toaster.create({
        id: 'app-update',
        type: 'info',
        description: m.update_available(),
        duration: Number.POSITIVE_INFINITY,
        action: {
            label: m.update_reload(),
            onClick: () => {
                // Another tab already switched to it: the page only has to
                // load again.
                if (!registration?.waiting) {
                    window.location.reload();
                    return;
                }
                updateRequested = true;
                registration.waiting.postMessage({ type: 'SKIP_WAITING' });
            },
        },
    });
}

// How often to look again while the tab stays in front, which brings neither
// `focus` nor `visibilitychange`.
const RETRY_MS = 10 * 60 * 1000;

/** Look for the new worker of a version SvelteKit has seen, until it waits.
 *
 * Without this, a tab left open would not offer the update: the browser looks
 * for a new worker only when a page loads. Tried at once, then each time the
 * user comes back to the app or the server comes back, and every few minutes.
 * Returns a function that stops looking. */
export function followUpdate(): () => void {
    /** Look once, without waiting for the answer. */
    const check = () => void checkForUpdate();
    /** Look when the user comes back to the app. */
    const checkIfVisible = () => {
        if (document.visibilityState === 'visible') check();
    };
    // Called at once with the current state, so this is also the first try.
    const stopFollowingNetwork = offline.subscribe((isOffline) => {
        if (!isOffline) check();
    });
    document.addEventListener('visibilitychange', checkIfVisible);
    window.addEventListener('focus', check);
    const timer = setInterval(check, RETRY_MS);
    return () => {
        stopFollowingNetwork();
        document.removeEventListener('visibilitychange', checkIfVisible);
        window.removeEventListener('focus', check);
        clearInterval(timer);
    };
}

// The check under way, shared by the events that come together, such as
// `focus` and `visibilitychange` on a return to the tab.
let checking: Promise<void> | undefined;

/** Fetch the service worker again, unless a new one is already on its way. */
export function checkForUpdate(): Promise<void> {
    if (!registration || registration.installing || registration.waiting) {
        return Promise.resolve();
    }
    checking ??= fetchWorker(registration).finally(() => {
        checking = undefined;
    });
    return checking;
}

/** Ask the browser to fetch the worker again. */
async function fetchWorker(found: ServiceWorkerRegistration): Promise<void> {
    try {
        await found.update();
    } catch (error) {
        reportFailure(error);
    }
}

/** Report a worker that could not be fetched or run: a deployment went wrong.
 *
 * Not when the server is out of reach or in maintenance, since its return tries
 * again, nor when the browser does not allow service workers on this site. */
function reportFailure(error: unknown): void {
    if (get(offline) || get(maintenance)) return;
    if (error instanceof DOMException && error.name === 'SecurityError') return;
    Sentry.captureException(error, { level: 'warning' });
}
