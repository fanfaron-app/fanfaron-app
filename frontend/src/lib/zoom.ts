// The zoom of the sheet-music reader: its bounds, its steps, and the geometry
// that keeps the passage being looked at under the fingers.

/** The sheet at the width of the screen. */
export const MIN_ZOOM = 1;
/** Three times the width of the screen, as far as Newzik goes. */
export const MAX_ZOOM = 3;
/** Where a double tap takes a sheet at the width of the screen. */
export const DOUBLE_TAP_ZOOM = 2;
/** The levels the buttons and the keys step through. */
export const ZOOM_LEVELS = [1, 1.25, 1.5, 2, 2.5, 3];

/** A pinch that ends this close to the width of the screen was not meant as a
 *  zoom. Left as it is, it would stop the swipe to the next piece for no
 *  reason the reader could see. */
const SNAP_BELOW = 1.1;

/** The most one wheel event may zoom by. A mouse wheel notch reports about a
 *  hundred pixels, where a trackpad pinch reports a few at a time. */
const WHEEL_STEP = 1.25;

export interface Point {
    x: number;
    y: number;
}

export interface Region {
    x: number;
    y: number;
    width: number;
    height: number;
}

/** Keep a zoom within its bounds. */
export function clampZoom(zoom: number): number {
    return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom));
}

/** The next level up or down from `zoom`. */
export function stepZoom(zoom: number, direction: 1 | -1): number {
    const epsilon = 0.001;
    if (direction > 0) {
        return ZOOM_LEVELS.find((level) => level > zoom + epsilon) ?? MAX_ZOOM;
    }
    return ZOOM_LEVELS.findLast((level) => level < zoom - epsilon) ?? MIN_ZOOM;
}

/** The zoom a gesture rests at once the fingers are lifted. */
export function settledZoom(zoom: number): number {
    return zoom < SNAP_BELOW ? MIN_ZOOM : clampZoom(zoom);
}

/** How much one Ctrl + wheel event zooms by. Trackpads send a pinch this way
 *  too (Chrome, Firefox and Safari since 15). The factor follows pdf.js. */
export function wheelZoomFactor(deltaY: number, deltaMode: number): number {
    // deltaMode 1 counts lines and 2 counts pages, rather than pixels.
    const pixels = deltaY * (deltaMode === 1 ? 16 : deltaMode === 2 ? 800 : 1);
    const factor = Math.exp(-pixels / 100);
    return Math.min(WHEEL_STEP, Math.max(1 / WHEEL_STEP, factor));
}

/** Where to scroll once the sheet is `ratio` times larger, to keep the sheet
 *  point at `from` under `to`.
 *
 *  Points are relative to the scroll port's box. `padding` is where the sheet
 *  starts in the port: the port's padding, and any space that centres a sheet
 *  smaller than the port. It does not grow with the sheet, so it is taken out
 *  before scaling. `paddingAfter` is where the sheet starts once zoomed, when
 *  that space changes with the zoom. Two different points make a pinch pan
 *  the sheet along with the fingers. */
export function scrollAfterZoom(
    scroll: Point,
    padding: Point,
    from: Point,
    to: Point,
    ratio: number,
    paddingAfter: Point = padding,
): Point {
    return {
        x: (scroll.x + from.x - padding.x) * ratio + paddingAfter.x - to.x,
        y: (scroll.y + from.y - padding.y) * ratio + paddingAfter.y - to.y,
    };
}

/** The part of a page to draw sharp, in CSS pixels of the page as shown, and
 *  the device pixels per CSS pixel to draw it at.
 *
 *  The visible part of the page, with some margin around it so that a short
 *  move does not show the stretched page underneath. The margin shrinks, then
 *  goes, then the resolution drops, to stay under the canvas ceiling. */
export function detailRegion(
    visible: Region,
    page: { width: number; height: number },
    dpr: number,
    ceiling: number,
): Region & { scale: number } {
    for (const margin of [0.5, 0.25, 0]) {
        const x = Math.max(0, visible.x - visible.width * margin);
        const y = Math.max(0, visible.y - visible.height * margin);
        const right = Math.min(
            page.width,
            visible.x + visible.width * (1 + margin),
        );
        const bottom = Math.min(
            page.height,
            visible.y + visible.height * (1 + margin),
        );
        const width = right - x;
        const height = bottom - y;
        if (width * height * dpr * dpr <= ceiling) {
            return { x, y, width, height, scale: dpr };
        }
    }
    const area = visible.width * visible.height;
    return { ...visible, scale: Math.sqrt(ceiling / area) };
}

/** Whether `outer` holds the whole of `inner`, give or take a pixel. */
export function covers(outer: Region, inner: Region): boolean {
    const slack = 1;
    return (
        inner.x >= outer.x - slack &&
        inner.y >= outer.y - slack &&
        inner.x + inner.width <= outer.x + outer.width + slack &&
        inner.y + inner.height <= outer.y + outer.height + slack
    );
}
