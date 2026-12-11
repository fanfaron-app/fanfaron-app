/** Width of the strip along the left edge that starts a back drag.
 *
 *  Android's gesture navigation claims roughly the first 20px for the system
 *  back and never hands those touches to the WebView, so on such devices this
 *  gesture simply never arms and the system back takes over — which routes
 *  through the same history and plays the same reverse transition. */
export const EDGE_ZONE_PX = 24;

let armed = false;

/** Kept in a module rather than a store because SwipeContainer reads it from a
 *  touch handler, outside any component's reactive scope. */
export function setBackGestureArmed(value: boolean): void {
    armed = value;
}

/** Whether the left edge is currently reserved for the back drag, so the
 *  prev/next swipe can stand aside there instead of racing it. */
export function isBackGestureArmed(): boolean {
    return armed;
}
