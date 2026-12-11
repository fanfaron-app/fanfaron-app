// Whether the app has shown its first page. The loads of that page may wait
// a little for their lists: see `firstPageReady` in lib/prefetch.ts.

let started = false;

/** Record that the app has shown its first page. */
export function markAppStarted(): void {
    started = true;
}

/** Whether the app has shown its first page. */
export function appStarted(): boolean {
    return started;
}
