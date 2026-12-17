import { hashKey, type QueryKey } from '@tanstack/svelte-query';
import type { Action } from 'svelte/action';
import { get } from 'svelte/store';
import * as m from '#lib/paraglide/messages.js';
import { queryClient } from '#lib/query.ts';
import { offline } from '#lib/stores/network.ts';
import { readOnlyBand } from '#lib/stores/readOnlyBand.ts';
import { toaster } from '#lib/toast.ts';
import { hasPersisted } from './persister';

/**
 * Blocking writes while offline or while the band is read-only, and saying so.
 * Reads are never blocked: cached content, downloaded sheet music and local
 * sharing all keep working.
 *
 * Two kinds of guard. The offline ones block what needs the server. The write
 * ones also block what would change a read-only band. What each musician keeps
 * the hand on in a read-only band (their own settings, leaving it, deleting
 * it) takes the offline ones.
 */

// One toast id per reason. The same control is often tapped twice before the
// message registers, and Zag refreshes a toast that already carries its id
// instead of stacking a second one.
const OFFLINE_NOTICE_ID = 'offline-blocked';
const READ_ONLY_NOTICE_ID = 'read-only-blocked';
const BLOCKED_CLASS = 'write-blocked';

/** Why a control is blocked right now, or null when it is not. */
function blockedBy(readOnly: boolean): 'offline' | 'read-only' | null {
    if (get(offline)) return 'offline';
    if (readOnly && get(readOnlyBand) !== null) return 'read-only';
    return null;
}

/** The toast for each reason: its id, and what it says. */
const NOTICES = {
    offline: () => ({
        id: OFFLINE_NOTICE_ID,
        description: m.offline_actionUnavailable(),
    }),
    'read-only': () => ({
        id: READ_ONLY_NOTICE_ID,
        description: m.readOnly_actionUnavailable({
            band: get(readOnlyBand) ?? '',
        }),
    }),
};

/** Tell the user why the control did nothing. */
function notifyBlocked(reason: 'offline' | 'read-only'): void {
    toaster.warning(NOTICES[reason]());
}

/** True when blocked, and then also tells the user why nothing happened. */
function blocked(readOnly: boolean): boolean {
    const reason = blockedBy(readOnly);
    if (reason === null) return false;
    notifyBlocked(reason);
    return true;
}

/**
 * Whether a detail route would have something to show if opened right now.
 * Online, always: the server answers. Offline, only if its query is in memory
 * or saved on the device.
 *
 * For the panes that pick an item on their own. A detail whose load comes up
 * empty throws, and the section's `+error.svelte` turns that into a message in
 * the pane — which is the right outcome for a tap the musician made, and a
 * pointless one to walk into unprompted.
 */
export async function readableNow(queryKey: QueryKey): Promise<boolean> {
    if (!get(offline)) return true;
    if (queryClient.getQueryData(queryKey) !== undefined) return true;
    return hasPersisted(hashKey(queryKey));
}

/**
 * True while offline — and then also tells the user why nothing happened. Call
 * it first in the entry points the actions below cannot reach: a form
 * submitted with Enter, a Skeleton component that exposes no element of its
 * own, a drop, an upload.
 */
export function blockedOffline(): boolean {
    return blocked(false);
}

/** As `blockedOffline`, and also true while the band is read-only. */
export function writesBlocked(): boolean {
    return blocked(true);
}

interface GuardOptions {
    /** False for a control that must stay usable. */
    enabled?: boolean;
    /** Whether a read-only band blocks the control too, not only being offline. */
    readOnly: boolean;
}

/**
 * Mark a control: dimmed and announced as disabled while blocked, with its
 * clicks swallowed. Deliberately NOT the `disabled` attribute — a disabled
 * control receives no events, so the tap that asks "why is this greyed out?"
 * never arrives and nothing is left to answer it with.
 *
 * One guard per element: a second one, even turned off, would clear the
 * `aria-disabled` the first one set. A control that picks its kind of guard
 * passes `readOnly` here rather than stacking `offlineGuard` and `writeGuard`.
 */
export const controlGuard: Action<HTMLElement, GuardOptions> = (
    node,
    options,
) => {
    let enabled = options.enabled ?? true;
    let readOnly = options.readOnly;
    let reason: 'offline' | 'read-only' | null = null;

    function sync(): void {
        reason = enabled ? blockedBy(readOnly) : null;
        node.classList.toggle(BLOCKED_CLASS, reason !== null);
        if (reason !== null) node.setAttribute('aria-disabled', 'true');
        else node.removeAttribute('aria-disabled');
    }

    // Capture phase, and stopImmediatePropagation: Svelte delegates
    // `onclick` to the root and SvelteKit intercepts link clicks there too,
    // so swallowing the event on the way down is what keeps both of them
    // from running.
    function onClick(event: MouseEvent): void {
        if (reason === null) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        notifyBlocked(reason);
    }
    node.addEventListener('click', onClick, true);

    // Two subscriptions rather than one derived store: a derived value that
    // stays the same notifies nobody, and sync reads both stores itself.
    const unsubscribers = [
        offline.subscribe(sync),
        readOnlyBand.subscribe(sync),
    ];

    return {
        update(next) {
            enabled = next.enabled ?? true;
            readOnly = next.readOnly;
            sync();
        },
        destroy() {
            for (const unsubscribe of unsubscribers) unsubscribe();
            node.removeEventListener('click', onClick, true);
        },
    };
};

/** `controlGuard` of one kind, turned off by passing `false`. */
function guard(readOnly: boolean): Action<HTMLElement, boolean | undefined> {
    return (node, enabled = true) => {
        const guarded = controlGuard(node, { enabled, readOnly });
        return {
            update(next = true) {
                guarded?.update?.({ enabled: next, readOnly });
            },
            destroy() {
                guarded?.destroy?.();
            },
        };
    };
}

/** For a control that needs the server but may be used in a read-only band. */
export const offlineGuard = guard(false);

/** For a control that changes the band. */
export const writeGuard = guard(true);
