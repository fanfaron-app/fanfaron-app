/**
 * The two thresholds the whole app adapts on, and the only place they are
 * written down in JS.
 *
 * They are the Material 3 window size class lower bounds. Material draws a
 * hard line between the two questions a breakpoint can answer, and so do we:
 *
 * - `NAV_RAIL` (medium, 600) — how you navigate. Material's navigation suite
 *   shows a bottom bar for a compact window and a rail for everything else.
 * - `TWO_PANES` (expanded, 840) — how many panes fit. Material's list-detail
 *   scaffold shows list and detail together only from expanded up; compact and
 *   medium get one pane at a time.
 *
 * Which means a window can perfectly well have a rail and a single pane, and
 * between 600 and 840 it does. Anything asking "am I on desktop?" is asking the
 * wrong question — pick the threshold that matches what the code does with the
 * answer.
 *
 * Keep in sync with the --breakpoint-* tokens in app.css: the `medium:` and
 * `expanded:` Tailwind variants are the same two lines expressed in CSS.
 */
export const MEDIUM = 600;
export const EXPANDED = 840;

/** The navigation rail has replaced the bottom bar. */
export const NAV_RAIL = `(min-width: ${MEDIUM}px)`;
/** The bottom bar is showing — the complement of NAV_RAIL. */
export const NAV_BAR = `(max-width: ${MEDIUM - 0.02}px)`;
/** Master and detail are side by side. */
export const TWO_PANES = `(min-width: ${EXPANDED}px)`;
/** A single pane fills the content area — the complement of TWO_PANES. */
export const ONE_PANE = `(max-width: ${EXPANDED - 0.02}px)`;

/** Whether master and detail are side by side right now. */
export function hasTwoPanes(): boolean {
    return window.matchMedia(TWO_PANES).matches;
}

/** Whether the navigation rail has replaced the bottom bar right now. */
export function hasNavRail(): boolean {
    return window.matchMedia(NAV_RAIL).matches;
}
