/**
 * Back closes the open sheet or full-screen photo instead of leaving the page:
 * the Android back button and gesture, a browser's back button.
 *
 * Opening one adds a history entry listing it in `page.state.overlays`; back
 * removes the entry and the overlay closes. An overlay closed another way
 * leaves its entry behind, and a tidy-up goes back over it once no navigation
 * is under way. A rare case may still cost one extra back press.
 *
 * `pushState` is deprecated in SvelteKit 3 for `goto(url, { shallow: true })`,
 * which runs the navigation hooks: the edit pages' guard would block a sheet,
 * and the member card and the photo would close at once. Only this module
 * calls it.
 */
import { untrack } from 'svelte';
import { pushState } from '$app/navigation';
import { navigating, page } from '$app/state';

interface Overlay {
    /** Its token in `page.state.overlays`, new for each opening. Empty until
     *  its entry is added, and if adding it failed. */
    token: string;
    /** The address it was opened at. */
    at: string;
    /** Its entry is being added. */
    pending: boolean;
    isOpen: () => boolean;
    close: () => void;
}

/** The open overlays, innermost last. */
const opened: Overlay[] = [];
let counter = 0;
let started = false;
let tidyPending = false;
// Entries are added one after the other: `pushState` resolves the address
// before it writes, and the next one must list what the previous one wrote.
let pushes: Promise<void> = Promise.resolve();
// A link to another page of the app was just clicked. SvelteKit lets the page
// repaint before it navigates (a frame, up to 100 ms), so `navigating` says
// nothing yet. Going back meanwhile would cancel that navigation.
let linkFollowed = false;
let linkTimer: ReturnType<typeof setTimeout> | undefined;

/** How long a clicked link may take to start its navigation, with room to
 *  spare for a slow phone. */
const LINK_GRACE_MS = 1000;
/** Callers of `overlaysSettled` still waiting. */
const settleWaiters: (() => void)[] = [];
/** How long `overlaysSettled` waits at most: a navigation must not hang on a
 *  tidy-up that never comes. */
const SETTLE_LIMIT_MS = 1000;
/** Tokens of this page load: history keeps those of an earlier one. */
// Not crypto.randomUUID: it needs a secure context, which a phone reaching the
// dev server by its address over HTTP is not.
const LOAD = Math.random().toString(36).slice(2, 10);

/** The overlays listed in the current history entry, innermost last. */
function listed(): string[] {
    return page.state.overlays ?? [];
}

/** An address without its `#fragment`, which `pushState('')` does not keep. */
function withoutHash(href: string): string {
    const at = href.indexOf('#');
    return at < 0 ? href : href.slice(0, at);
}

/** Whether a click follows a link to another page of the app. Its default
 *  action is not checked: SvelteKit prevents it on every link it routes. */
function followsAppLink(event: MouseEvent): boolean {
    if (event.button !== 0) return false;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
        return false;
    const link = (event.target as Element | null)?.closest('a[href]');
    if (!(link instanceof HTMLAnchorElement)) return false;
    return (
        link.origin === location.origin &&
        !link.hasAttribute('download') &&
        (link.target === '' || link.target === '_self')
    );
}

/** Give an overlay an entry of its own, over the current one. */
function push(overlay: Overlay): void {
    overlay.pending = true;
    pushes = pushes.then(async () => {
        // Closed before its turn came: it needs no entry.
        if (!opened.includes(overlay)) return;
        const token = `overlay-${LOAD}-${++counter}`;
        try {
            await pushState('', {
                ...page.state,
                overlays: [...listed(), token],
            });
            overlay.token = token;
            overlay.at = withoutHash(page.url.href);
        } catch {
            // No entry: back leaves the page, as it did before.
        } finally {
            overlay.pending = false;
        }
    });
}

/** Drop an overlay from the open ones. */
function forget(overlay: Overlay): void {
    const index = opened.indexOf(overlay);
    if (index >= 0) opened.splice(index, 1);
}

/** Whether the current entry belongs to an overlay that is closed. */
function closedOnTop(): boolean {
    const top = listed().at(-1);
    return (
        !!top &&
        !opened.some((overlay) => overlay.token === top && overlay.isOpen())
    );
}

/** Let the waiters go once no closed overlay holds the current entry. */
function settle(): void {
    if (closedOnTop()) return;
    for (const done of settleWaiters.splice(0)) done();
}

/**
 * Wait until back has gone over the entries of overlays that closed.
 *
 * A navigation that replaces the current entry waits for this. Otherwise,
 * right after a sheet closes, it would replace the sheet's entry rather than
 * the page's.
 */
export async function overlaysSettled(): Promise<void> {
    await pushes;
    await new Promise<void>((resolve) => {
        const done = () => {
            clearTimeout(timer);
            const index = settleWaiters.indexOf(done);
            if (index >= 0) settleWaiters.splice(index, 1);
            resolve();
        };
        const timer = setTimeout(done, SETTLE_LIMIT_MS);
        settleWaiters.push(done);
        settle();
    });
}

/** Close what the current entry no longer lists. */
function reconcile(tokens: string[]): void {
    for (const overlay of [...opened].reverse()) {
        if (overlay.pending || overlay.token === '') continue;
        if (tokens.includes(overlay.token)) continue;
        forget(overlay);
        // Still open on the same page: back took its entry away. Otherwise it
        // was closed, or the page changed under it; either way it has no
        // entry now.
        if (overlay.isOpen() && withoutHash(page.url.href) === overlay.at)
            overlay.close();
    }
    scheduleTidy();
    settle();
}

/** Go back over an entry whose overlay is no longer open, on the next turn
 *  and only while no navigation is under way: going back would cancel it. */
function scheduleTidy(): void {
    if (tidyPending) return;
    tidyPending = true;
    setTimeout(() => {
        tidyPending = false;
        if (navigating.to || linkFollowed) return;
        const top = listed().at(-1);
        if (top && !opened.some((overlay) => overlay.token === top))
            history.back();
    }, 0);
}

/** Watch the history entry once for the whole app. */
function start(): void {
    if (started) return;
    started = true;
    $effect.root(() => {
        $effect(() => {
            const tokens = listed();
            untrack(() => reconcile(tokens));
        });
        // A navigation that ends, or is cancelled, may leave an entry to tidy.
        $effect(() => {
            if (navigating.to) {
                linkFollowed = false;
                clearTimeout(linkTimer);
                return;
            }
            untrack(() => scheduleTidy());
        });
    });
    document.addEventListener(
        'click',
        (event) => {
            if (!followsAppLink(event)) return;
            linkFollowed = true;
            clearTimeout(linkTimer);
            // A link that starts no navigation (prevented, or the same page)
            // holds the tidy-up back no longer than this.
            linkTimer = setTimeout(() => {
                linkFollowed = false;
                scheduleTidy();
            }, LINK_GRACE_MS);
        },
        true,
    );
}

/** Let back close an overlay. Call it while the component initialises.
 *
 * `isOpen` reads whether it is open; `close` closes it. */
export function closeOnBack(isOpen: () => boolean, close: () => void): void {
    start();
    let current: Overlay | null = null;

    $effect(() => {
        const open = isOpen();
        untrack(() => {
            if (open && !current) {
                current = { token: '', at: '', pending: false, isOpen, close };
                opened.push(current);
                push(current);
            } else if (!open && current) {
                forget(current);
                current = null;
                scheduleTidy();
            }
        });
    });

    // Destroyed while open: its entry is tidied up like any other.
    $effect(() => () => {
        if (!current) return;
        forget(current);
        current = null;
        scheduleTidy();
    });
}
