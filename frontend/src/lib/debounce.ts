/** A debounced callback: each call restarts the wait. */
export type Debounced = (() => void) & {
    /** Drop the call still waiting, if any. */
    cancel(): void;
};

/** Create a debounced version of a callback. */
export function debounce(fn: () => void, delayMs: number): Debounced {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const debounced = () => {
        clearTimeout(timer);
        timer = setTimeout(fn, delayMs);
    };
    debounced.cancel = () => clearTimeout(timer);
    return debounced;
}
