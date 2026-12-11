import { readable } from 'svelte/store';
import { browser } from '$app/env';

/**
 * True on touch / coarse-pointer devices (phones, tablets) where the native
 * camera capture (`<input capture>`) is meaningful. On desktop the `capture`
 * hint is ignored, so camera-only affordances are hidden there.
 */
export const coarsePointer = readable(false, (set) => {
    if (!browser) return;
    const mq = window.matchMedia('(pointer: coarse)');
    set(mq.matches);
    const handler = (e: MediaQueryListEvent) => set(e.matches);
    mq.addEventListener('change', handler);
    return () => mq.removeEventListener('change', handler);
});
