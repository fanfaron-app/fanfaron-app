import { Capacitor } from '@capacitor/core';
import { API_BASE } from '#lib/api.ts';
import { goto } from '$app/navigation';

let initialized = false;

/** The page of the app a shared link leads to, or null when the link is not to
 *  the app's own site. */
export function appLinkPath(url: string, site: string): string | null {
    if (!site) return null;
    try {
        const link = new URL(url);
        if (link.origin !== new URL(site).origin) return null;
        return `${link.pathname}${link.search}${link.hash}`;
    } catch {
        return null;
    }
}

/** Open the page of a link Android hands to the app. */
function openLink(url: string): void {
    const path = appLinkPath(url, API_BASE);
    if (path) void goto(path);
}

/** Open in the app the shared links Android sends to it (App Links, see
 *  AndroidManifest.xml). Set up from the root layout, so that an invitation
 *  reaches someone who is not signed in yet. */
export async function setupAppLinks(): Promise<void> {
    if (initialized || !Capacitor.isNativePlatform()) return;
    initialized = true;
    try {
        const { App } = await import('@capacitor/app');
        // The link that starts the app comes this way too: Capacitor keeps the
        // event until a listener is added. App.getLaunchUrl() would not do: it
        // keeps answering that link after every reload of the page.
        App.addListener('appUrlOpen', ({ url }) => openLink(url));
    } catch (error) {
        console.debug('Capacitor app links setup failed:', error);
    }
}
