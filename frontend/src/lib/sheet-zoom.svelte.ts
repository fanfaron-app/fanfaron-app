import { flushSync } from 'svelte';
import type { ZoomGestureOptions } from '#lib/actions/zoomGestures.ts';
import { displayLocale } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    clampZoom,
    MAX_ZOOM,
    MIN_ZOOM,
    type Point,
    scrollAfterZoom,
    settledZoom,
    stepZoom,
} from '#lib/zoom.ts';

/** The zoom as a percentage, written the reader's way. */
export function zoomLabel(value: number): string {
    return new Intl.NumberFormat(displayLocale(), {
        style: 'percent',
        maximumFractionDigits: 0,
    }).format(value);
}

/** The zoom of a sheet in a scroll port: a part in the sheet-music reader, a
 *  picture or a PDF in the media viewer.
 *
 *  The sheet grows with `level`, and the port is scrolled so that the point
 *  under the fingers or the cursor stays there. The caller binds `scroller`
 *  to the port and gives the gestures to `zoomGestures`. */
export class SheetZoom {
    /** How many times the width of the port the sheet is shown at. */
    level = $state(MIN_ZOOM);
    /** Said by screen readers once a zoom ends, rather than at each step. */
    announcement = $state('');
    /** The scroll port the sheet moves in. */
    scroller: HTMLElement | undefined = $state();
    /** True while a zoom moves the sheet, until the next frame. The scroll
     *  event it causes comes before then, and is not the reader's. */
    scrolling = false;

    readonly #enabled: () => boolean;
    readonly #offset: (level: number) => Point;

    /** `enabled` says whether there is a sheet to zoom. Without one, a zoom
     *  would only stop the swipe to the next sheet. `offset` is the space
     *  that centres a sheet smaller than the port, at a given zoom, on top of
     *  the port's padding. */
    constructor(
        options: {
            enabled?: () => boolean;
            offset?: (level: number) => Point;
        } = {},
    ) {
        this.#enabled = options.enabled ?? (() => true);
        this.#offset = options.offset ?? (() => ({ x: 0, y: 0 }));
    }

    /** The sheet is larger than the port. */
    get zoomed(): boolean {
        return this.level > MIN_ZOOM;
    }

    /** The zoom can go no higher. */
    get atMax(): boolean {
        return this.level >= MAX_ZOOM;
    }

    /** Getters rather than values: an action reads its parameters once. */
    readonly gestures: ZoomGestureOptions = {
        zoom: () => this.level,
        zoomTo: (next, from, to) => this.zoomTo(next, from, to),
        settle: () => this.settle(),
    };

    /** Back to the width of the port at once, with nothing to announce: for a
     *  new sheet or a closed viewer. */
    clear(): void {
        this.level = MIN_ZOOM;
        this.announcement = '';
    }

    /** The middle of the port on screen. */
    centre(): Point {
        const rect = this.scroller?.getBoundingClientRect();
        return rect
            ? { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 }
            : { x: 0, y: 0 };
    }

    /** Change the zoom and keep the sheet point at `from` under `to`. Points
     *  are in client coordinates. */
    zoomTo(next: number, from: Point, to: Point): void {
        if (!this.#enabled()) return;
        const target = clampZoom(next);
        const port = this.scroller;
        if (!port) {
            this.level = target;
            return;
        }
        const rect = port.getBoundingClientRect();
        const style = getComputedStyle(port);
        const padding = {
            x: Number.parseFloat(style.paddingLeft) || 0,
            y: Number.parseFloat(style.paddingTop) || 0,
        };
        const before = this.#offset(this.level);
        const after = this.#offset(target);
        const scroll = scrollAfterZoom(
            { x: port.scrollLeft, y: port.scrollTop },
            { x: padding.x + before.x, y: padding.y + before.y },
            { x: from.x - rect.left, y: from.y - rect.top },
            { x: to.x - rect.left, y: to.y - rect.top },
            target / this.level,
            { x: padding.x + after.x, y: padding.y + after.y },
        );
        this.level = target;
        // The sheet must have its new size before it can be scrolled to match.
        flushSync();
        this.scrolling = true;
        port.scrollLeft = scroll.x;
        port.scrollTop = scroll.y;
        requestAnimationFrame(() => {
            this.scrolling = false;
        });
    }

    /** A zoom gesture, button or key is done: snap to the page width when
     *  close to it, and say the level. */
    settle(): void {
        if (!this.#enabled()) return;
        const target = settledZoom(this.level);
        if (target !== this.level) {
            const centre = this.centre();
            this.zoomTo(target, centre, centre);
        }
        this.announcement = m.partitions_zoomLevel({
            level: zoomLabel(this.level),
        });
    }

    /** One level up or down, about the middle of the port. */
    step(direction: 1 | -1): void {
        const centre = this.centre();
        this.zoomTo(stepZoom(this.level, direction), centre, centre);
        this.settle();
    }

    /** Back to the width of the port. */
    reset(): void {
        const centre = this.centre();
        this.zoomTo(MIN_ZOOM, centre, centre);
        this.settle();
    }

    /** The zoom keys: Ctrl or Cmd with +, - or 0, as for the browser's own
     *  zoom (a bare + would be a one-key shortcut, WCAG 2.1.4). Zoomed, the
     *  left and right arrows move along the sheet, as the finger does.
     *  Returns true when the key was used. */
    handleKey(event: KeyboardEvent): boolean {
        if (!this.#enabled()) return false;
        if ((event.ctrlKey || event.metaKey) && !event.altKey) {
            const action =
                event.key === '+' || event.key === '='
                    ? () => this.step(1)
                    : event.key === '-'
                      ? () => this.step(-1)
                      : event.key === '0'
                        ? () => this.reset()
                        : null;
            if (action) {
                event.preventDefault();
                action();
                return true;
            }
        }
        if (
            this.zoomed &&
            (event.key === 'ArrowLeft' || event.key === 'ArrowRight')
        ) {
            event.preventDefault();
            const step = (this.scroller?.clientWidth ?? 0) / 4;
            this.scroller?.scrollBy({
                left: event.key === 'ArrowLeft' ? -step : step,
            });
            return true;
        }
        return false;
    }
}
