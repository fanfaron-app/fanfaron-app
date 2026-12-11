import { tick } from 'svelte';
import { hasTwoPanes } from '#lib/breakpoints.ts';
import { SECTION_SUBROUTES } from '#lib/nav.ts';

/** How two views relate to each other. MD3 gives each relationship its own
 *  transition, so the movement itself says whether you went sideways, deeper,
 *  or back — the motion carries information rather than decorating. */
export type NavKind =
    | 'top'
    | 'sibling'
    | 'forward'
    | 'back'
    | 'lateral-prev'
    | 'lateral-next'
    | 'morph';

/** Name worn by the page content, and — during a container transform — by the
 *  row it grows out of. Pairing those two snapshots is the whole trick. */
const CONTENT_NAME = 'fanfaron-content';

/** How long a load may take before its navigation gives up on animating.
 *  startViewTransition holds the old snapshot on screen for as long as its
 *  callback runs, so a slow page would otherwise look frozen and then jump. */
const LOAD_BUDGET_MS = 250;

interface NavigationLike {
    from: { url: URL } | null;
    to: { url: URL } | null;
    type: string;
    delta?: number;
    complete: Promise<void>;
}

let skipNext = false;
let pendingMorph = false;
let pendingLateral: 'prev' | 'next' | null = null;
let morphSource: HTMLElement | null = null;
let morphToken = 0;
let navToken = 0;
/** The view transition on screen, if any. */
let running: ViewTransition | null = null;

/** Skip the next transition, for navigations that animate themselves (a swipe
 *  has already moved the content by the time it commits). */
export function skipNextViewTransition(): void {
    skipNext = true;
}

/** Declare the direction of a prev/next move, which the URLs alone can't tell:
 *  both neighbours sit at the same depth in the same section. */
export function markLateralNavigation(direction: 'prev' | 'next'): void {
    pendingLateral = direction;
}

/** Sub-routes that replace a section's whole shell instead of filling its
 *  detail pane. Both panes change at once, so they are not a descent. */
const FULL_PAGE_SUBROUTES = new Set(['events/matrix']);

interface PathInfo {
    scope: string | null;
    section: string;
    depth: number;
    fullPage: boolean;
}

/** Split a path into the three things that decide the relationship: which band
 *  (or the aggregated scope), which section, and how deep inside it. */
function parse(pathname: string): PathInfo {
    const scoped = pathname.match(/^\/fanfare\/([^/]+)(?:\/(.*))?$/);
    const scope = scoped ? scoped[1] : null;
    const rest = scoped ? (scoped[2] ?? '') : pathname;
    const segments = rest.split('/').filter(Boolean);
    // A section tab (partitions/setlists, expenses/by-event…) is a sibling of
    // its section root, not a child, so it must not read as a descent.
    const isTab = SECTION_SUBROUTES.has(segments.slice(0, 2).join('/'));
    return {
        scope,
        section: segments[0] ?? '',
        depth: segments.length - (isTab ? 1 : 0),
        fullPage: FULL_PAGE_SUBROUTES.has(segments.slice(0, 2).join('/')),
    };
}

/** Pick the transition for a navigation, or null when it shouldn't animate.
 *  The two intents are passed in rather than read from the module: the caller
 *  consumes them first, so that an aborted navigation can't leak one. */
function classify(
    navigation: NavigationLike,
    morph: boolean,
    lateral: 'prev' | 'next' | null,
): NavKind | null {
    const from = navigation.from?.url;
    const to = navigation.to?.url;
    if (!from || !to) return null;
    // Query-only changes (filter sync, flash cleanup) aren't view changes, and
    // used to cross-fade the whole page on every filter tap.
    if (from.pathname === to.pathname) return null;
    if (morph) return 'morph';
    if (lateral) return lateral === 'prev' ? 'lateral-prev' : 'lateral-next';
    // A full page has no depth to go back from: the back button leaves it as
    // its link does.
    if (fullPageSwitch(navigation)) return 'top';
    // History traversal knows its own direction, whatever the paths suggest.
    if (navigation.type === 'popstate') {
        return (navigation.delta ?? 0) < 0 ? 'back' : 'forward';
    }
    const a = parse(from.pathname);
    const b = parse(to.pathname);
    if (a.scope !== b.scope || a.section !== b.section) return 'top';
    if (b.depth > a.depth) return 'forward';
    if (b.depth < a.depth) return 'back';
    // Two items at the same depth. The URLs carry no order, so this fades
    // through like a top-level move — but in a master-detail only the detail
    // pane changes, which the desktop rules need to tell apart from a move to
    // another section.
    return a.depth > 1 ? 'sibling' : 'top';
}

/** Whether a move switches between the tabs of one section (Pieces and
 *  Setlists): same band, same section, both at its top level. Only then do
 *  the tabs keep their place; arriving from another section, they belong to
 *  the page and fade in with it. */
function isTabSwitch(navigation: NavigationLike): boolean {
    const from = navigation.from?.url;
    const to = navigation.to?.url;
    if (!from || !to || from.pathname === to.pathname) return false;
    const a = parse(from.pathname);
    const b = parse(to.pathname);
    return (
        a.scope === b.scope &&
        a.section === b.section &&
        a.depth === 1 &&
        b.depth === 1
    );
}

/** How a move relates to a page that replaces the whole shell, such as the
 *  attendance table. 'pair' between the table and its own section's list,
 *  'other' for any other move into or out of it, such as to an event's page,
 *  null when no full page is involved. The header and every pane change at
 *  once either way. */
function fullPageSwitch(navigation: NavigationLike): 'pair' | 'other' | null {
    const from = navigation.from?.url;
    const to = navigation.to?.url;
    if (!from || !to || from.pathname === to.pathname) return null;
    const a = parse(from.pathname);
    const b = parse(to.pathname);
    if (!a.fullPage && !b.fullPage) return null;
    const other = a.fullPage ? b : a;
    const pair =
        a.scope === b.scope && a.section === b.section && other.depth === 1;
    return pair ? 'pair' : 'other';
}

function pageContent(): HTMLElement | null {
    return document.querySelector<HTMLElement>('[data-page-content]');
}

/** The element named fanfaron-content: a band's page, or a page outside a
 *  band's shell. */
function namedContent(): HTMLElement | null {
    return pageContent() ?? document.querySelector<HTMLElement>('.vt-content');
}

/** Fit the content's snapshot to the screen, for view-transitions.css. It
 *  scales around the middle of the screen, rather than around the middle of
 *  the page, which may run far below the screen. And it is cut where the
 *  header ends: what the header hides must not show as the snapshot scales. */
function fitToScreen(side: 'old' | 'new'): void {
    const content = namedContent();
    if (!content) return;
    const top = content.getBoundingClientRect().top;
    // The first header may be a hidden one, such as the list's beside an
    // event in the all-bands view.
    const header = [...document.querySelectorAll('.vt-header')].find(
        (el) => el.getClientRects().length > 0,
    );
    const headerEnd = header ? header.getBoundingClientRect().bottom : 0;
    const root = document.documentElement.style;
    root.setProperty(
        `--vt-${side}-origin-y`,
        `${window.innerHeight / 2 - top}px`,
    );
    root.setProperty(
        `--vt-${side}-clip-top`,
        `${Math.max(headerEnd - top, 0)}px`,
    );
}

/** Drop what a transition set on the root. */
function clearTransitionMarks(): void {
    const root = document.documentElement;
    delete root.dataset.nav;
    delete root.dataset.navTab;
    delete root.dataset.navFull;
    delete root.dataset.navIn;
    for (const side of ['old', 'new']) {
        root.style.removeProperty(`--vt-${side}-origin-y`);
        root.style.removeProperty(`--vt-${side}-clip-top`);
    }
}

/** Hand the content's transition name back after a container transform. The row
 *  keeps it only for the outgoing snapshot; the destination reclaims it before
 *  the incoming one is taken. */
function endMorph(): void {
    if (morphSource) {
        morphSource.style.removeProperty('view-transition-name');
        morphSource = null;
    }
    pageContent()?.style.removeProperty('view-transition-name');
}

/** Whether an element is drawn in a snapshot of the transition. An element
 *  with no named ancestor stays live, like the master pane on desktop. */
function inSnapshot(el: Element): boolean {
    for (let node: Element | null = el; node; node = node.parentElement) {
        if (getComputedStyle(node).viewTransitionName !== 'none') return true;
    }
    return false;
}

/** Show at once the skeletons that mounted in a snapshot of the transition.
 *  The snapshot already fades in, so their usual delay would show it empty
 *  first, then the skeletons. The mark stays after the transition: taking
 *  the animation back would restart it and hide them again. */
function showSkeletonsNow(): void {
    for (const el of document.querySelectorAll<HTMLElement>(
        '.skeleton-delayed',
    )) {
        if (inSnapshot(el)) el.dataset.showNow = '';
    }
}

/** Resolve once no view transition runs, at once if none does. Heavy work
 *  that is not needed on screen yet waits for it: mounting it during the
 *  animation would drop frames. A transition that starts meanwhile is
 *  waited for too. */
export async function transitionSettled(): Promise<void> {
    while (running) {
        await running.finished.catch(() => {});
    }
}

/** Svelte action for a master row: opening it morphs the row into the detail
 *  page (MD3 container transform) as long as the detail replaces the list. Two
 *  panes opt out — the row stays visible in the master, so there is nothing to
 *  morph away. */
export function morphToDetail(node: HTMLElement) {
    function onclick(event: MouseEvent) {
        // Let modified clicks (new tab, download) go through untouched.
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.button)
            return;
        if (event.defaultPrevented) return;
        // Rows carry other controls than the link — an attendance button, a
        // menu — and those must not arm a morph that never navigates.
        const link = (event.target as Element | null)?.closest('a[href]');
        if (!link || !node.contains(link)) return;
        if (hasTwoPanes()) return;
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches)
            return;
        const content = pageContent();
        if (!content) return;
        // The row borrows the content's name for the outgoing snapshot: two
        // elements can't share one, and the pairing is what drives the morph.
        endMorph();
        const row = node.closest('li') ?? node;
        content.style.viewTransitionName = 'none';
        row.style.viewTransitionName = CONTENT_NAME;
        morphSource = row;
        pendingMorph = true;
        // A click that ends up not navigating (blocked, cancelled) would
        // otherwise leave the content without its transition name. The token
        // keeps a stale timer from disarming a morph armed after it.
        const token = ++morphToken;
        setTimeout(() => {
            if (!pendingMorph || token !== morphToken) return;
            pendingMorph = false;
            endMorph();
        }, 600);
    }
    node.addEventListener('click', onclick);
    return {
        destroy() {
            node.removeEventListener('click', onclick);
        },
    };
}

/** Run a navigation inside a typed view transition. Returns the promise
 *  SvelteKit awaits, or nothing at all to navigate without animating. */
export function navigateWithTransition(
    navigation: NavigationLike,
): Promise<void> | undefined {
    const skipped = skipNext;
    const morph = pendingMorph;
    const lateral = pendingLateral;
    skipNext = false;
    pendingMorph = false;
    pendingLateral = null;

    const supported = typeof document.startViewTransition === 'function';
    const reduced = window.matchMedia(
        '(prefers-reduced-motion: reduce)',
    ).matches;
    const kind =
        !skipped && supported && !reduced
            ? classify(navigation, morph, lateral)
            : null;

    if (!kind) {
        if (morph) endMorph();
        return;
    }

    return new Promise((resolve) => {
        // Navigations overlap — a master that auto-selects its first item fires
        // a second one straight away — and without this the first to settle
        // strips the attribute the second is still animating against.
        const token = ++navToken;
        // Clear the marks of a navigation this one cuts short.
        clearTransitionMarks();
        document.documentElement.dataset.nav = kind;
        if (isTabSwitch(navigation)) {
            document.documentElement.dataset.navTab = '';
        }
        const full = kind === 'top' ? fullPageSwitch(navigation) : null;
        if (full) {
            document.documentElement.dataset.navFull = full;
        }
        // The morph pairs the two snapshots on purpose: it keeps one name. So
        // does the desktop, see view-transitions.css.
        const apart = kind !== 'morph' && !hasTwoPanes();
        if (apart) fitToScreen('old');
        let loaded = false;
        let cut = false;
        const transition = document.startViewTransition(async () => {
            resolve();
            await navigation.complete;
            await tick();
            loaded = true;
            if (kind === 'morph') {
                // Reclaim the name before the incoming snapshot is taken.
                endMorph();
                const content = pageContent();
                if (content) content.style.viewTransitionName = CONTENT_NAME;
            }
            // The incoming content takes a name of its own, see
            // view-transitions.css.
            // Not for a navigation that another one has cut short since.
            if (apart && token === navToken) {
                document.documentElement.dataset.navIn = '';
            }
            // A cut transition shows the page with no fade, so its skeletons
            // keep their delay.
            if (!cut) showSkeletonsNow();
        });
        running = transition;
        // Once the incoming snapshot is taken: a page such as the agenda
        // scrolls to where it opens only after it has mounted.
        if (apart) {
            transition.ready.then(
                () => fitToScreen('new'),
                () => {},
            );
        }
        const settle = () => {
            if (running === transition) running = null;
            if (token === navToken) clearTransitionMarks();
            endMorph();
        };
        transition.finished.then(settle, settle);
        // Only a slow load forfeits the animation. The deadline must not reach
        // past the load, or it would cut the animation short instead — the
        // animation has not even started while the page is still loading.
        setTimeout(() => {
            if (loaded) return;
            cut = true;
            transition.skipTransition();
        }, LOAD_BUDGET_MS);
    });
}
