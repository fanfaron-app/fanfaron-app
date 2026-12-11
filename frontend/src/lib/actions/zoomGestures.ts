import type { Action } from 'svelte/action';
import {
    DOUBLE_TAP_ZOOM,
    MIN_ZOOM,
    type Point,
    wheelZoomFactor,
} from '#lib/zoom.ts';

// The zoom gestures of the sheet-music reader: a pinch and a double tap on a
// touch screen, Ctrl + wheel on a computer, where a trackpad pinch arrives the
// same way. Moving around a zoomed sheet is left to the browser's own
// scrolling, and to `dragToScroll` for the mouse.
//
// Touch events rather than pointer events, as in pdf.js: the browser keeps
// scrolling with one finger, and only a second finger is taken over. With
// pointer events, `touch-action` would have to turn the browser's scrolling off
// to see the pinch, and the sheet would then have to be panned by hand.

/** Two taps further apart than this are two single taps. */
const DOUBLE_TAP_MS = 300;
/** A finger that moves further than this is scrolling, not tapping. */
const TAP_SLOP_PX = 10;
/** How far apart the two taps of a double tap may land. */
const DOUBLE_TAP_SLOP_PX = 30;
/** A wheel or a trackpad sends no event when the gesture ends. */
const WHEEL_SETTLE_MS = 400;

export interface ZoomGestureOptions {
    /** The zoom now. */
    zoom: () => number;
    /** Change the zoom and keep the sheet point at `from` under `to`. Points
     *  are in client coordinates. */
    zoomTo: (zoom: number, from: Point, to: Point) => void;
    /** The gesture is over. */
    settle: () => void;
}

/** How far apart two fingers are. */
function distance(a: Touch, b: Touch): number {
    return Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
}

/** The point halfway between two fingers. */
function midpoint(a: Touch, b: Touch): Point {
    return { x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2 };
}

/** Zoom the sheet held in `node`, a scroll port, by the gestures above. */
export const zoomGestures: Action<HTMLElement, ZoomGestureOptions> = (
    node,
    initial,
) => {
    let options = initial;
    let pinch: { distance: number; zoom: number; mid: Point } | null = null;
    // The single finger down now, while it may still be a tap.
    let tap: (Point & { time: number }) | null = null;
    let lastTap: (Point & { time: number }) | null = null;
    let wheelTimer: ReturnType<typeof setTimeout> | undefined;

    /** A second finger starts a pinch; a single one may be a tap. */
    function onTouchStart(event: TouchEvent): void {
        if (event.touches.length === 2) {
            // The browser would scroll with the two fingers, or zoom the
            // whole window.
            if (event.cancelable) event.preventDefault();
            const [a, b] = [event.touches[0], event.touches[1]];
            pinch = {
                distance: distance(a, b),
                zoom: options.zoom(),
                mid: midpoint(a, b),
            };
            tap = null;
            lastTap = null;
            return;
        }
        const touch = event.touches[0];
        tap =
            event.touches.length === 1
                ? { x: touch.clientX, y: touch.clientY, time: event.timeStamp }
                : null;
    }

    /** Zoom along with the pinch, or stop treating a moving finger as a tap. */
    function onTouchMove(event: TouchEvent): void {
        if (pinch && event.touches.length >= 2) {
            const [a, b] = [event.touches[0], event.touches[1]];
            const mid = midpoint(a, b);
            const spread = distance(a, b);
            // A move that cannot be cancelled belongs to a scroll the first
            // finger had already started: the browser pans with the fingers
            // itself, and panning here as well would move the sheet twice.
            const from = event.cancelable ? pinch.mid : mid;
            if (event.cancelable) event.preventDefault();
            if (pinch.distance > 0) {
                options.zoomTo(
                    (pinch.zoom * spread) / pinch.distance,
                    from,
                    mid,
                );
            }
            pinch.mid = mid;
            return;
        }
        const touch = event.touches[0];
        if (
            tap &&
            touch &&
            Math.hypot(touch.clientX - tap.x, touch.clientY - tap.y) >
                TAP_SLOP_PX
        ) {
            tap = null;
        }
    }

    /** End a pinch, or count a tap towards a double tap. */
    function onTouchEnd(event: TouchEvent): void {
        if (pinch) {
            if (event.touches.length < 2) {
                pinch = null;
                options.settle();
            }
            return;
        }
        const down = tap;
        tap = null;
        if (
            !down ||
            event.touches.length > 0 ||
            event.timeStamp - down.time > DOUBLE_TAP_MS
        ) {
            return;
        }
        const here = { x: down.x, y: down.y, time: event.timeStamp };
        if (
            lastTap &&
            here.time - lastTap.time < DOUBLE_TAP_MS &&
            Math.hypot(here.x - lastTap.x, here.y - lastTap.y) <
                DOUBLE_TAP_SLOP_PX
        ) {
            // No click after it, nor the browser's own double tap zoom.
            if (event.cancelable) event.preventDefault();
            lastTap = null;
            const target =
                options.zoom() > MIN_ZOOM ? MIN_ZOOM : DOUBLE_TAP_ZOOM;
            options.zoomTo(target, here, here);
            options.settle();
            return;
        }
        lastTap = here;
    }

    /** The browser took the touch over. */
    function onTouchCancel(): void {
        tap = null;
        if (pinch) {
            pinch = null;
            options.settle();
        }
    }

    /** Ctrl + wheel, or a trackpad pinch. */
    function onWheel(event: WheelEvent): void {
        if (!event.ctrlKey && !event.metaKey) return;
        // Otherwise the browser zooms the whole window.
        event.preventDefault();
        const point = { x: event.clientX, y: event.clientY };
        options.zoomTo(
            options.zoom() * wheelZoomFactor(event.deltaY, event.deltaMode),
            point,
            point,
        );
        clearTimeout(wheelTimer);
        wheelTimer = setTimeout(() => options.settle(), WHEEL_SETTLE_MS);
    }

    const active = { passive: false };
    node.addEventListener('touchstart', onTouchStart, active);
    node.addEventListener('touchmove', onTouchMove, active);
    node.addEventListener('touchend', onTouchEnd, active);
    node.addEventListener('touchcancel', onTouchCancel);
    node.addEventListener('wheel', onWheel, active);

    return {
        update(next) {
            options = next;
        },
        destroy() {
            clearTimeout(wheelTimer);
            node.removeEventListener('touchstart', onTouchStart);
            node.removeEventListener('touchmove', onTouchMove);
            node.removeEventListener('touchend', onTouchEnd);
            node.removeEventListener('touchcancel', onTouchCancel);
            node.removeEventListener('wheel', onWheel);
        },
    };
};
