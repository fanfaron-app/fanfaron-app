import type { Action } from 'svelte/action';

// On a computer, a zoomed sheet is dragged around with the mouse, as a picture
// or a map is. A touch screen already scrolls it under the finger, and a pen
// keeps its own gestures, so only the mouse is taken.

/** Where a press counts as on the scroll bar when the bar takes no room of
 *  its own and shows over the content (macOS, overlay scroll bars). */
const OVERLAY_BAR_PX = 16;

export interface DragToScrollOptions {
    /** Whether a drag moves the content now. */
    enabled: boolean;
}

/** Scroll `node`, a scroll port, by dragging its content with the mouse.
 *  `data-dragging` is set on it while a drag is under way. */
export const dragToScroll: Action<HTMLElement, DragToScrollOptions> = (
    node,
    initial,
) => {
    let enabled = initial.enabled;
    // The pointer that holds the content, and where it was at the last move.
    let drag: { pointer: number; x: number; y: number } | null = null;

    /** Whether a press lands on a scroll bar rather than on the content. */
    function onScrollBar(event: PointerEvent): boolean {
        const rect = node.getBoundingClientRect();
        const right = node.clientLeft + node.clientWidth;
        const bottom = node.clientTop + node.clientHeight;
        const barX = node.offsetWidth - right - node.clientLeft;
        const barY = node.offsetHeight - bottom - node.clientTop;
        return (
            event.clientX - rect.left >=
                right - (barX > 0 ? 0 : OVERLAY_BAR_PX) ||
            event.clientY - rect.top >= bottom - (barY > 0 ? 0 : OVERLAY_BAR_PX)
        );
    }

    /** The left button grabs the content. */
    function onPointerDown(event: PointerEvent): void {
        if (!enabled || event.pointerType !== 'mouse' || event.button !== 0)
            return;
        if (onScrollBar(event)) return;
        drag = { pointer: event.pointerId, x: event.clientX, y: event.clientY };
        node.setPointerCapture(event.pointerId);
        node.dataset.dragging = '';
    }

    /** The content follows the mouse. Each move is applied from the last one,
     *  so a scroll made meanwhile, by the wheel or a zoom, is kept. */
    function onPointerMove(event: PointerEvent): void {
        if (!drag || event.pointerId !== drag.pointer) return;
        // The release went elsewhere: a menu, another window.
        if ((event.buttons & 1) === 0) {
            stop();
            return;
        }
        node.scrollLeft -= event.clientX - drag.x;
        node.scrollTop -= event.clientY - drag.y;
        drag.x = event.clientX;
        drag.y = event.clientY;
    }

    /** Let the content go. */
    function stop(): void {
        if (!drag) return;
        const { pointer } = drag;
        drag = null;
        delete node.dataset.dragging;
        if (node.hasPointerCapture(pointer))
            node.releasePointerCapture(pointer);
    }

    /** The button is released, or the pointer was taken away. */
    function onPointerEnd(event: PointerEvent): void {
        if (drag && event.pointerId === drag.pointer) stop();
    }

    node.addEventListener('pointerdown', onPointerDown);
    node.addEventListener('pointermove', onPointerMove);
    node.addEventListener('pointerup', onPointerEnd);
    node.addEventListener('pointercancel', onPointerEnd);
    node.addEventListener('lostpointercapture', onPointerEnd);

    return {
        update(next) {
            enabled = next.enabled;
            if (!enabled) stop();
        },
        destroy() {
            stop();
            node.removeEventListener('pointerdown', onPointerDown);
            node.removeEventListener('pointermove', onPointerMove);
            node.removeEventListener('pointerup', onPointerEnd);
            node.removeEventListener('pointercancel', onPointerEnd);
            node.removeEventListener('lostpointercapture', onPointerEnd);
        },
    };
};
