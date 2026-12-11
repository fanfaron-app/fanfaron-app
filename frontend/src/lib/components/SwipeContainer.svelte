<script lang="ts">
import type { Snippet } from 'svelte';
import { tick } from 'svelte';
import { EDGE_ZONE_PX, isBackGestureArmed } from '#lib/backGesture.ts';
import { fillRemaining } from '#lib/fill-remaining.ts';
import { isModalOpen, isOverlayOpen } from '#lib/modal.ts';
import { navProgress } from '#lib/stores/navProgress.svelte.ts';
import {
    markLateralNavigation,
    skipNextViewTransition,
} from '#lib/view-transition.ts';
import { goto, preloadData } from '$app/navigation';

interface Props {
    children: Snippet;
    previous?: Snippet;
    next?: Snippet;
    previousHref?: string | null;
    nextHref?: string | null;
    /** Reach into the gutter of the pane around: `-mx-4` + `px-4` on panels,
     *  and `-mx-6` + `px-6` in the detail pane. `list` keeps to `-mx-4` at
     *  every width, for a list pane, whose gutter stays 16 px. Off inside the
     *  full-screen viewer, which manages its own padding. */
    bleed?: boolean | 'list';
    /** Fill a fixed-height parent (`h-full`) instead of growing with content —
     *  used inside the viewer dialog where the sheet scrolls internally. */
    fill?: boolean;
    /** Bow out of touch swipes while the native full-screen dialog is open, so
     *  its own inner SwipeContainer drives the swipe rather than this one via
     *  event bubbling. Set on the layout containers. */
    guardOverlay?: boolean;
    /** Mount the neighbor preview panels permanently (off-screen at rest)
     *  instead of only during a drag, so heavy content (a rendered PDF) is
     *  ready the instant the swipe begins rather than loading mid-gesture. */
    eager?: boolean;
    /** Claim what is left of the window when the content falls short of it, so
     *  the gesture answers a finger anywhere on the page rather than only on
     *  the few rows a short list happens to draw — a tab pager over an empty
     *  queue would otherwise be unusable. Purely a floor for the touch surface:
     *  the track draws nothing, and it stops above the reserve the layout
     *  already keeps for the nav bar and the FAB so the page gains no scroll.
     *  The 18rem is that reserve plus what sits above the track — app bar and
     *  tab bar — rounded up, since erring high only shortens the track while
     *  erring low would hand the page a scrollbar over nothing. */
    fillWindow?: boolean;
    /** Reach down to the bottom of the screen, so a short detail answers a
     *  swipe below its last line too. Unlike `fillWindow`, the space is
     *  measured: what sits above a detail differs from one section to the
     *  next. Ignored with `fill`, which already sets the height. */
    fillToBottom?: boolean;
    /** Answer the arrow keys as well as the finger. On by default: a track
     *  that fills the screen is the page, and a keyboard reader moves through
     *  it the same way. Turned off where a second track shares the screen —
     *  the master pane's tabs beside a detail pane — since the two would
     *  otherwise both act on one key press. The tabs stay reachable by Tab. */
    keyboard?: boolean;
    /** Which neighbor the gesture has committed to, from the moment the finger
     *  leaves the screen until the navigation lands — read it to move the page
     *  chrome (title, actions) with the panel that is sliding in, rather than
     *  letting it lag a full animation behind. Null while dragging: the gesture
     *  is still reversible, and a header that names a page the reader can back
     *  out of would also be offering that page's actions. */
    committedSide?: 'previous' | 'next' | null;
    /** Replace the history entry rather than add one: in the reader, back
     *  closes the reader instead of going through each piece read. */
    replace?: boolean;
    /** Leave the touches to the content: a zoomed sheet moves sideways under
     *  the finger instead of going to the neighbor. */
    disabled?: boolean;
}

let {
    children,
    previous,
    next,
    previousHref = null,
    nextHref = null,
    bleed = true,
    fill = false,
    guardOverlay = false,
    eager = false,
    fillWindow = false,
    fillToBottom = false,
    keyboard = true,
    committedSide = $bindable(null),
    replace = false,
    disabled = false,
}: Props = $props();

let containerEl: HTMLElement;
let contentEl: HTMLElement;
let containerWidth = $state(0);
let dragX = $state(0);
let isDragging = $state(false);
let isAnimating = $state(false);

let touchStartX = 0;
let touchStartY = 0;
let lastTouchX = 0;
let lastTouchTime = 0;
let isHorizontalSwipe: boolean | null = null;
// Set at touchstart when this container should ignore the whole gesture (a
// modal/dialog is up). Kept for the whole gesture so a bubbled touchmove can't
// re-arm a swipe after we bowed out.
let bailed = false;
// The neighbour this gesture has already asked the router to load, so it is
// asked once rather than on every move.
let preloadedHref: string | null = null;

/** Point the router's preload cache at the neighbour the finger is heading for.
 *  SvelteKit keeps a single preloaded load — a second preloadData discards the
 *  first — so the layout preloading both neighbours leaves whichever it asked
 *  for last. Without this the other direction re-runs its load on commit, and
 *  the progress bar goes up over content the swipe has already put on screen. */
function preloadNeighbor(dx: number) {
    if (preloadedHref) return;
    if (Math.abs(dx) < 40) return;
    const href = dx > 0 ? previousHref : nextHref;
    if (!href) return;
    preloadedHref = href;
    preloadData(href);
}

$effect(() => {
    if (!fillToBottom || fill || !containerEl) return;
    return fillRemaining(containerEl, contentEl).destroy;
});

// Register touchmove with { passive: false } so preventDefault() works
$effect(() => {
    if (!containerEl) return;
    containerEl.addEventListener('touchmove', handleTouchMove, {
        passive: false,
    });
    return () => {
        containerEl.removeEventListener('touchmove', handleTouchMove);
    };
});

function handleTouchStart(e: TouchEvent) {
    if (isAnimating) return;
    // Bow out under a Skeleton modal (e.g. a ConfirmDialog over the detail
    // pane). With guardOverlay set, also bow out under the native full-screen
    // <dialog> — its own inner SwipeContainer drives that swipe. Without it,
    // the native dialog is NOT guarded (its touches bubble here to drive the
    // swipe, the original behaviour).
    bailed = disabled || (guardOverlay ? isOverlayOpen() : isModalOpen());
    if (bailed) return;
    // A second finger makes it a pinch, not a swipe: give up the gesture, and
    // put back a panel the first finger had started to drag.
    if (e.touches.length > 1) {
        bailed = true;
        if (isDragging && !isAnimating) cancelSwipe();
        return;
    }
    const touch = e.touches[0];
    // Leave the left edge to the back drag rather than racing it: both gestures
    // are a rightward pull, and the neighbor is still reachable a thumb's width
    // further in.
    if (isBackGestureArmed() && touch.clientX <= EDGE_ZONE_PX) {
        bailed = true;
        return;
    }
    touchStartX = touch.clientX;
    touchStartY = touch.clientY;
    lastTouchX = touch.clientX;
    lastTouchTime = performance.now();
    isHorizontalSwipe = null;
    isDragging = false;
    dragX = 0;
    preloadedHref = null;
}

function handleTouchMove(e: TouchEvent) {
    if (bailed || isAnimating) return;
    const touch = e.touches[0];
    const dx = touch.clientX - touchStartX;
    const dy = touch.clientY - touchStartY;

    if (isHorizontalSwipe === null) {
        if (Math.abs(dx) <= 10 && Math.abs(dy) <= 10) return;
        isHorizontalSwipe = Math.abs(dx) > Math.abs(dy);
        if (!isHorizontalSwipe) return;
        isDragging = true;
        // Fall through instead of waiting for the next move: the browser hands an
        // un-prevented touchmove to the compositor, and every later move of the
        // gesture then arrives with cancelable=false, so the preventDefault()
        // below would be ignored for the rest of the swipe.
    }

    if (!isHorizontalSwipe) return;

    e.preventDefault();
    preloadNeighbor(dx);

    let raw = dx;
    // Elastic resistance when no neighbor
    if (raw > 0 && !previousHref) raw *= 0.15;
    if (raw < 0 && !nextHref) raw *= 0.15;

    dragX = raw;
    lastTouchX = touch.clientX;
    lastTouchTime = performance.now();
}

function handleTouchEnd(e: TouchEvent) {
    if (bailed) {
        // A finger still down carries on the gesture this container gave up.
        if (e.touches.length > 0) return;
        bailed = false;
        isDragging = false;
        return;
    }
    if (!isDragging || isAnimating) {
        isDragging = false;
        return;
    }

    const endX = e.changedTouches[0].clientX;
    const endTime = performance.now();
    const dt = endTime - lastTouchTime;
    const velocity = dt > 0 ? (endX - lastTouchX) / dt : 0;

    const threshold = containerWidth * 0.3;
    const velocityThreshold = 0.5;

    if (
        dragX > 0 &&
        previousHref &&
        (dragX > threshold || velocity > velocityThreshold)
    ) {
        completeSwipe('right', previousHref);
    } else if (
        dragX < 0 &&
        nextHref &&
        (Math.abs(dragX) > threshold || velocity < -velocityThreshold)
    ) {
        completeSwipe('left', nextHref);
    } else {
        cancelSwipe();
    }
}

function completeSwipe(direction: 'left' | 'right', href: string) {
    isAnimating = true;
    dragX = direction === 'left' ? -containerWidth : containerWidth;
    // Announce the outcome now rather than when the route lands: the panel is
    // already sliding over the viewport, and the navigation below is held back
    // a whole animation so the outgoing panel doesn't swap content mid-flight.
    // Chrome that waits for it reads as catching up.
    committedSide = direction === 'left' ? 'next' : 'previous';

    setTimeout(async () => {
        skipNextViewTransition();
        // Only silence the progress bar when a panel actually slid in: it now
        // fills the viewport and stays there until the load resolves, so the
        // bar would read as a stall over a page that looks final. With no
        // neighbour to show, the track is blank and the bar is the only sign
        // that anything is happening.
        navProgress.silent = direction === 'left' ? !!next : !!previous;
        try {
            // Preserve the scroll position across the swipe. The preview panel is
            // absolute within the scrolled track, so it already shows the incoming
            // item at the current offset; keeping goto from resetting scroll
            // (reset: false) lands the routed page at that same offset — no jump to the
            // top once the swipe settles.
            await goto(href, { reset: false, replace });
        } finally {
            navProgress.silent = false;
        }
        // Reset in the same microtask as goto resolution. Handing the header
        // back is safe in the same breath: the routed page has declared its
        // own by now, and PageHeader never clears on unmount, so the store
        // cannot blank between the two.
        committedSide = null;
        dragX = 0;
        isDragging = false;
        isAnimating = false;
        // Wait for Svelte to flush DOM before allowing new interactions
        await tick();
    }, 200);
}

function cancelSwipe() {
    isAnimating = true;
    dragX = 0;
    setTimeout(() => {
        isDragging = false;
        isAnimating = false;
    }, 200);
}

const transitionStyle = $derived(
    isAnimating ? 'transition: transform 0.2s ease-out;' : '',
);

// Desktop keyboard navigation: arrows move to the neighbor. Ignored while
// typing in a field, or when an overlay is open — the full-screen viewer (a
// native <dialog>) handles its own arrows, and a modal shouldn't be swiped
// out from under.
$effect(() => {
    if (!keyboard) return;
    function onKey(e: KeyboardEvent) {
        // A widget that uses the arrows itself (a radio group: the attendance
        // answer, the role) has taken the key: it must not also change page.
        if (e.defaultPrevented) return;
        const t = e.target as HTMLElement | null;
        if (
            t &&
            (t.tagName === 'INPUT' ||
                t.tagName === 'TEXTAREA' ||
                t.tagName === 'SELECT' ||
                t.isContentEditable)
        ) {
            return;
        }
        if (isOverlayOpen()) return;
        if (e.key === 'ArrowLeft' && previousHref) {
            e.preventDefault();
            markLateralNavigation('prev');
            goto(previousHref, { replace });
        } else if (e.key === 'ArrowRight' && nextHref) {
            e.preventDefault();
            markLateralNavigation('next');
            goto(nextHref, { replace });
        }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
});

// The track cancels the gutter of the pane around, and each panel puts it back.
const trackBleed = $derived(
    bleed === 'list' ? '-mx-4' : bleed ? '-mx-4 expanded:-mx-6' : '',
);
const panelBleed = $derived(
    bleed === 'list' ? 'px-4' : bleed ? 'px-4 expanded:px-6' : '',
);
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<!--
	The track clips sideways (see `.swipe-track`), and `flow-root` keeps the
	children's margins inside it, as the hidden overflow it replaces did.

	Full-bleed: the swipe track cancels the wrapper's gutter (`-mx-4` on a
	phone, `-mx-6` in the detail pane) so neighbor panels slide in from the
	edge, while each panel puts the padding back (`px-4`, `px-6`) so content
	keeps its inset. A row that reaches into the gutter, such as a list row
	whose hover runs past its text, is then not cut by the track's clip.
-->
<div
	class="swipe-track relative flow-root touch-pan-y {disabled ? 'touch-pan-x' : ''} {trackBleed} {fill ? 'h-full' : ''} {fillWindow ? 'min-h-[calc(100dvh-18rem)] expanded:min-h-0' : ''}"
	bind:this={containerEl}
	bind:clientWidth={containerWidth}
	ontouchstart={handleTouchStart}
	ontouchend={handleTouchEnd}
>
	{#if previous && previousHref && (eager || dragX > 0)}
		<div
			class="swipe-panel absolute inset-y-0 w-full {panelBleed}"
			style="transform: translateX({dragX - containerWidth}px); {transitionStyle}"
			inert
			aria-hidden="true"
		>
			{@render previous()}
		</div>
	{/if}

	<div
		bind:this={contentEl}
		class="{panelBleed} {fill ? 'h-full' : ''}"
		style={dragX !== 0 || isAnimating ? `transform: translateX(${dragX}px); ${transitionStyle}` : ''}
	>
		{@render children()}
	</div>

	{#if next && nextHref && (eager || dragX < 0)}
		<div
			class="swipe-panel absolute inset-y-0 w-full {panelBleed}"
			style="transform: translateX({dragX + containerWidth}px); {transitionStyle}"
			inert
			aria-hidden="true"
		>
			{@render next()}
		</div>
	{/if}

</div>

<style>
	/* `clip`, not `hidden`: a hidden overflow made the track a scroll
	   container, and a sticky element inside (the meal counts of an event)
	   stuck to it instead of to the screen. `hidden` first, for the browsers
	   that do not know `clip` (Safari before 16). */
	.swipe-track {
		overflow-x: hidden;
		overflow-x: clip;
	}

	/* The same for a neighbour panel: hidden, it made the panel the scroll
	   container of the sticky parts of the page it shows, which then sat
	   off their place inside it. */
	.swipe-panel {
		overflow: hidden;
		overflow: clip;
	}
</style>
