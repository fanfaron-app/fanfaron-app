// The account's demo band: a band full of made-up content, to see what the app
// does before creating one. The server builds it on first opening, and deletes
// it when the user leaves it or after 30 days without a visit. A second band
// may go with it, to see what a musician of several bands sees.

import { get } from 'svelte/store';
import { apiFetch } from '#lib/api.ts';
import { readApiError } from '#lib/errors.ts';
import { homeHref } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    auth,
    type Fanfare,
    type User,
    userFanfares,
} from '#lib/stores/auth.ts';
import { toaster } from '#lib/toast.ts';
import { goto } from '$app/navigation';

/** The account's demo band, if it has one, without its second band. */
export function demoBand(fanfares: Fanfare[]): Fanfare | undefined {
    return fanfares.find(
        (f) => f.is_demo && !f.is_second_demo && !f.is_pending,
    );
}

/** The second band of the account's demo band, if it has one. */
export function secondDemoBand(fanfares: Fanfare[]): Fanfare | undefined {
    return fanfares.find((f) => f.is_second_demo && !f.is_pending);
}

/** The home of the demo band. */
export function demoHref(slug: string): string {
    return `/fanfare/${slug}/activity`;
}

/** A demo route refused: the message tells why, in the user's language. */
class DemoError extends Error {}

/** The message to show for a failed demo action. */
export function demoErrorMessage(err: unknown): string {
    return err instanceof DemoError ? err.message : m.common_connectionError();
}

/** Call a demo route that answers with the band, and refresh the account's
 *  bands. Returns the demo's slug. Throws a DemoError when the server
 *  refuses. */
async function build(path: string, fallback: () => string): Promise<string> {
    const response = await apiFetch(path, { method: 'POST' });
    if (!response.ok) {
        const message = await readApiError(response, fallback);
        // The bands may have changed all the same: a start-over that fails
        // once the old demo is deleted leaves none. The server's reason is
        // the one to tell, even when this refresh fails too.
        await auth.check(true).catch(() => false);
        throw new DemoError(message);
    }
    const { slug } = (await response.json()) as { slug: string };
    await auth.check(true);
    return slug;
}

/** Build the demo band if the account has none, without leaving the page. */
export async function activateDemo(): Promise<void> {
    await build('/api/demo', m.demo_failedToOpen);
}

/** Open the demo band, building it the first time. */
export async function openDemo(): Promise<void> {
    await goto(demoHref(await build('/api/demo', m.demo_failedToOpen)));
}

/** Open the demo band. Returns the message to show when that failed, or an
 *  empty string. */
export async function tryOpenDemo(): Promise<string> {
    try {
        await openDemo();
        return '';
    } catch (err) {
        return demoErrorMessage(err);
    }
}

/** Replace the demo band with a new one, as on the first day, without
 *  leaving the page. */
export async function resetDemo(): Promise<void> {
    await build('/api/demo/reset', m.demo_failedToStartOver);
}

/** Replace the demo band with a new one, then open it. */
export async function startDemoOver(): Promise<void> {
    let slug: string;
    try {
        slug = await build('/api/demo/reset', m.demo_failedToStartOver);
    } catch (err) {
        if (demoBand(get(userFanfares))) throw err;
        // The old demo went before the new one failed. Its pages, and the
        // banner that would show the error, go with it.
        toaster.error({ description: demoErrorMessage(err) });
        await goto(homeHref(get(userFanfares).filter((f) => !f.is_pending)));
        return;
    }
    await goto(demoHref(slug));
}

/** Add a second band to the demo band, without leaving the page. */
export async function addSecondDemo(): Promise<void> {
    await build('/api/demo/second', m.demo_secondFailedToAdd);
}

/** Delete the second band of the demo band, without leaving the page. */
export async function deleteSecondDemo(): Promise<void> {
    const response = await apiFetch('/api/demo/second', { method: 'DELETE' });
    if (!response.ok) {
        throw new DemoError(
            await readApiError(response, m.demo_secondFailedToDelete),
        );
    }
    await auth.check(true);
}

/** Delete the demo band, without leaving the page. */
export async function deleteDemo(): Promise<void> {
    const response = await apiFetch('/api/demo', { method: 'DELETE' });
    if (!response.ok) {
        throw new DemoError(await readApiError(response, m.demo_failedToLeave));
    }
    await auth.check(true);
}

/** Delete the demo band, then go home. */
export async function leaveDemo(): Promise<void> {
    await deleteDemo();
    await goto(homeHref(get(userFanfares).filter((f) => !f.is_pending)));
}

/** Whether the account may found a band now: it has the right, and no band
 *  without cover keeps it from founding another. */
export function mayCreateBand(user: User | null): boolean {
    return !!user?.can_create_bands && !user.band_creation_blocked_by;
}

/** Where "Create my band" leads from the demo: the onboarding form for an
 *  account with no other band, the settings pane otherwise. */
export function createBandHref(fanfares: Fanfare[]): string {
    const real = fanfares.filter((f) => !f.is_pending && !f.is_demo);
    return real.length > 0 ? '/settings/new-band' : '/fanfares/new';
}
