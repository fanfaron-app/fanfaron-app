<script lang="ts">
import { tick } from 'svelte';
import { prefersReducedMotion } from 'svelte/motion';
import { MediaQuery } from 'svelte/reactivity';
import { EDGE_ZONE_PX, setBackGestureArmed } from '#lib/backGesture.ts';
import { ONE_PANE } from '#lib/breakpoints.ts';
import { isOverlayOpen } from '#lib/modal.ts';
import { pageHeader } from '#lib/stores/pageHeader.ts';
import { skipNextViewTransition } from '#lib/view-transition.ts';
import { goto } from '$app/navigation';

/** Drag from the left edge to go back, following the finger. Renders nothing.
 *
 *  The destination cannot be revealed under the drag the way a native back does
 *  it: on mobile the master pane is unmounted while a detail is open, so there
 *  is nothing behind to uncover. The reveal is played back-to-back with the
 *  exit instead — the view leaves to the right, the destination slides in from
 *  the left. */

const COMMIT_RATIO = 0.35;
const COMMIT_VELOCITY = 0.5;
const ACCELERATE = 'cubic-bezier(0.3, 0, 0.8, 0.15)';
const DECELERATE = 'cubic-bezier(0.05, 0.7, 0.1, 1)';

// The drag itself is direct manipulation and stays; only the settle animations
// that run on their own after the finger lifts answer to reduced motion.
const reduced = $derived(prefersReducedMotion.current);
const exitMs = $derived(reduced ? 0 : 180);
const enterMs = $derived(reduced ? 0 : 220);

const backHref = $derived($pageHeader.backHref);
const onBack = $derived($pageHeader.onBack);
const onePane = new MediaQuery(ONE_PANE);
// The gesture pops a page stack, which is what navigation is while a detail
// replaces its list. Once the panes sit side by side there is no stack.
const canDrag = $derived(!!(backHref || onBack) && onePane.current);

$effect(() => {
    setBackGestureArmed(canDrag);
    return () => setBackGestureArmed(false);
});

let target: HTMLElement | null = null;
let startX = 0;
let startY = 0;
let lastX = 0;
let lastTime = 0;
let horizontal: boolean | null = null;
let dragging = false;
let animating = false;

function content(): HTMLElement | null {
    return document.querySelector<HTMLElement>('[data-page-content]');
}

function wait(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

function paint(travel: number) {
    if (!target) return;
    const progress = Math.min(1, travel / (window.innerWidth || 1));
    target.style.transformOrigin = 'left center';
    target.style.transform = `translateX(${travel}px) scale(${1 - progress * 0.04})`;
    target.style.willChange = 'transform';
}

function reset(el: HTMLElement | null) {
    if (!el) return;
    el.style.removeProperty('transition');
    el.style.removeProperty('transform');
    el.style.removeProperty('transform-origin');
    el.style.removeProperty('will-change');
}

function handleTouchStart(event: TouchEvent) {
    if (animating || isOverlayOpen()) return;
    const touch = event.touches[0];
    if (touch.clientX > EDGE_ZONE_PX) return;
    target = content();
    if (!target) return;
    startX = touch.clientX;
    startY = touch.clientY;
    lastX = touch.clientX;
    lastTime = performance.now();
    horizontal = null;
    dragging = true;
}

function handleTouchMove(event: TouchEvent) {
    if (!dragging || !target) return;
    const touch = event.touches[0];
    const dx = touch.clientX - startX;
    const dy = touch.clientY - startY;

    if (horizontal === null) {
        if (Math.abs(dx) <= 10 && Math.abs(dy) <= 10) return;
        horizontal = Math.abs(dx) > Math.abs(dy);
        if (!horizontal) {
            dragging = false;
            return;
        }
        // Fall through rather than wait for the next move: an un-prevented
        // touchmove hands the gesture to the compositor, and every later move
        // then arrives with cancelable=false.
    }

    event.preventDefault();
    lastX = touch.clientX;
    lastTime = performance.now();
    paint(Math.max(0, dx));
}

function handleTouchEnd(event: TouchEvent) {
    if (!dragging || !target) return;
    dragging = false;
    const touch = event.changedTouches[0];
    const travel = Math.max(0, touch.clientX - startX);
    const elapsed = performance.now() - lastTime;
    const velocity = elapsed > 0 ? (touch.clientX - lastX) / elapsed : 0;
    const back = onBack ?? backHref;

    if (
        back &&
        (travel > window.innerWidth * COMMIT_RATIO ||
            velocity > COMMIT_VELOCITY)
    ) {
        void commit(back);
    } else {
        cancel();
    }
}

/** Slide the view out, go back, and slide the destination in. `back` is a
 *  page to go to, or a step back within the page. */
async function commit(back: string | (() => void)) {
    const leaving = target;
    if (!leaving) return;
    animating = true;
    leaving.style.transition = `transform ${exitMs}ms ${ACCELERATE}`;
    leaving.style.transform = 'translateX(100%)';
    await wait(exitMs);

    leaving.style.transition = 'none';
    leaving.style.transform = 'translateX(-25%)';
    if (typeof back === 'string') {
        // The gesture is the animation: a view transition would snapshot the
        // view where the finger left it and fight the slide. A step back
        // within the page is no navigation, and would leave the skip for the
        // next one.
        skipNextViewTransition();
        await goto(back);
    } else {
        back();
        await tick();
    }

    const arriving = content() ?? leaving;
    // Flush the parked position, or the browser coalesces both writes into one
    // style change and there is nothing left to transition from.
    void arriving.offsetWidth;
    arriving.style.transition = `transform ${enterMs}ms ${DECELERATE}`;
    arriving.style.transform = 'translateX(0)';
    await wait(enterMs);
    reset(arriving);
    reset(leaving);
    target = null;
    animating = false;
}

/** Put the page back when the drag stops before the finger lifts. */
function handleTouchCancel() {
    dragging = false;
    cancel();
}

function cancel() {
    const el = target;
    if (!el) return;
    animating = true;
    el.style.transition = `transform ${enterMs}ms ${DECELERATE}`;
    el.style.transform = 'translateX(0)';
    setTimeout(() => {
        reset(el);
        target = null;
        animating = false;
    }, enterMs);
}

// Registered by hand because Svelte forces touchstart/touchmove listeners
// passive when they are written as attributes, and the drag has to
// preventDefault() to keep the page from scrolling under it.
//
// A blocking listener holds back every scroll until it returns. So the
// listeners are only there while the drag can start: on a list, with no back
// link, they would only slow the scroll down.
$effect(() => {
    if (!canDrag) return;
    const options = { passive: false } as const;
    window.addEventListener('touchstart', handleTouchStart, options);
    window.addEventListener('touchmove', handleTouchMove, options);
    window.addEventListener('touchend', handleTouchEnd);
    window.addEventListener('touchcancel', handleTouchCancel);
    return () => {
        window.removeEventListener('touchstart', handleTouchStart);
        window.removeEventListener('touchmove', handleTouchMove);
        window.removeEventListener('touchend', handleTouchEnd);
        window.removeEventListener('touchcancel', handleTouchCancel);
        // A drag cut short here would never see its touchend.
        if (dragging) handleTouchCancel();
    };
});
</script>
