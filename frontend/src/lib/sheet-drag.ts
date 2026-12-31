import { hasNavRail } from '#lib/breakpoints.ts';

/** The edge a phone sheet comes from, and goes back to. */
export type Edge = 'top' | 'bottom';

/** A sheet dragged past this share of its height closes on release. */
export const CLOSE_SHARE = 0.25;
/** A release faster than this, in px per ms toward the edge, closes too. */
export const FLING_SPEED = 0.5;
/** A finger that moves less than this, in px, is still a tap. */
export const SLOP = 6;
/** The speed on release is measured over this last stretch, in ms. */
const SPEED_WINDOW = 80;

/** One position of the sheet during a drag. */
interface Sample {
    time: number;
    offset: number;
}

/** How far the sheet moves toward its edge when the finger moves by `dy`.
 *  It never moves away from the edge. */
export function dragOffset(dy: number, edge: Edge): number {
    return Math.max(0, edge === 'bottom' ? dy : -dy);
}

/** Whether a sheet released at `offset`, moving at `speed`, closes. */
export function closesOnRelease(
    offset: number,
    height: number,
    speed: number,
): boolean {
    return offset > height * CLOSE_SHARE || speed > FLING_SPEED;
}

/** The speed toward the edge at release, in px per ms, over the last
 *  stretch. A finger that stopped before release has slowed down. */
export function releaseSpeed(samples: Sample[], now: number): number {
    const last = samples.at(-1);
    const first = samples.find((s) => now - s.time <= SPEED_WINDOW);
    if (!last || !first || now === first.time) return 0;
    return (last.offset - first.offset) / (now - first.time);
}

/** Let a phone sheet be dragged toward its edge to close it. The drag starts
 *  on the parts marked `data-sheet-grab`: the handle and the title, but not a
 *  button in the title's line. Below a share of the height, the sheet goes
 *  back in place. Returns a cleanup. */
export function dragToClose(
    panel: HTMLElement,
    edge: () => Edge,
    close: () => void,
): () => void {
    let pointer: number | null = null;
    let startX = 0;
    let startY = 0;
    let dragging = false;
    let samples: Sample[] = [];
    // The click that ends a drag must not reach the handle: it would close
    // the sheet that went back in place. It may come late, so it stays
    // swallowed until the next press.
    let swallowClick = false;

    /** Put the sheet back under the stylesheet's control. */
    function release() {
        pointer = null;
        dragging = false;
        samples = [];
        delete panel.dataset.dragging;
        panel.style.removeProperty('--sheet-drag');
    }

    /** Note a press on a grab part: it may become a drag. */
    function onpointerdown(event: PointerEvent) {
        swallowClick = false;
        if (!event.isPrimary || event.button !== 0 || hasNavRail()) return;
        const target = event.target as Element | null;
        // A button in the title's line keeps its press: a finger that slips a
        // little on it must not move the sheet.
        const part = target?.closest<HTMLElement>('button, [data-sheet-grab]');
        if (part?.dataset.sheetGrab === undefined) return;
        pointer = event.pointerId;
        startX = event.clientX;
        startY = event.clientY;
    }

    /** Start the drag once the finger has moved toward the edge, then make
     *  the sheet follow it. */
    function onpointermove(event: PointerEvent) {
        if (event.pointerId !== pointer) return;
        const dx = event.clientX - startX;
        const dy = event.clientY - startY;
        if (!dragging) {
            if (Math.abs(dx) >= SLOP && Math.abs(dx) > Math.abs(dy)) {
                pointer = null;
                return;
            }
            if (dragOffset(dy, edge()) < SLOP) return;
            dragging = true;
            // The sheet starts from where it is, not one slop further.
            startY = event.clientY;
            panel.setPointerCapture(event.pointerId);
            panel.dataset.dragging = '';
        }
        const offset = dragOffset(event.clientY - startY, edge());
        const shift = edge() === 'bottom' ? offset : -offset;
        panel.style.setProperty('--sheet-drag', `${shift}px`);
        samples.push({ time: event.timeStamp, offset });
        samples = samples.filter((s) => event.timeStamp - s.time <= 200);
    }

    /** Close the sheet, or let it slide back, from where the finger left
     *  it. */
    function onpointerup(event: PointerEvent) {
        if (event.pointerId !== pointer) return;
        if (!dragging) {
            pointer = null;
            return;
        }
        const offset = samples.at(-1)?.offset ?? 0;
        const speed = releaseSpeed(samples, event.timeStamp);
        const closes = closesOnRelease(offset, panel.offsetHeight, speed);
        swallowClick = true;
        // In the same frame: the exit starts from where the finger left the
        // sheet, or the sheet slides back from there.
        release();
        if (closes) close();
    }

    /** A drag that ends without a release puts the sheet back. */
    function onpointercancel(event: PointerEvent) {
        if (event.pointerId === pointer) release();
    }

    /** The panel lost the pointer: the drag ends too. A touch first holds
     *  the pointer on the part it pressed, which loses it to the panel as
     *  the drag starts; that loss is not the end of the drag. */
    function onlostpointercapture(event: PointerEvent) {
        if (event.target === panel) onpointercancel(event);
    }

    /** Swallow the click that ends a drag. A click from the keyboard
     *  (`detail` 0) is not one. */
    function onclick(event: MouseEvent) {
        if (!swallowClick || event.detail === 0) return;
        swallowClick = false;
        event.preventDefault();
        event.stopPropagation();
    }

    panel.addEventListener('pointerdown', onpointerdown);
    panel.addEventListener('pointermove', onpointermove);
    panel.addEventListener('pointerup', onpointerup);
    panel.addEventListener('pointercancel', onpointercancel);
    panel.addEventListener('lostpointercapture', onlostpointercapture);
    panel.addEventListener('click', onclick, { capture: true });
    return () => {
        release();
        panel.removeEventListener('pointerdown', onpointerdown);
        panel.removeEventListener('pointermove', onpointermove);
        panel.removeEventListener('pointerup', onpointerup);
        panel.removeEventListener('pointercancel', onpointercancel);
        panel.removeEventListener('lostpointercapture', onlostpointercapture);
        panel.removeEventListener('click', onclick, { capture: true });
    };
}
