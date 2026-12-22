/**
 * The preview of the page beside a detail, which a swipe slides in.
 *
 * The preview shows only the page that is beside now. While the page beside
 * loads, there is none: never the page that was beside before, which a swipe
 * would show by mistake. A late answer for a page no longer beside is
 * dropped. A page that fails to load, or is gone, shows no preview.
 */

import { untrack } from 'svelte';

/** The loaded preview of one side. */
export interface NeighborPreview<T> {
    readonly data: T | null;
}

/**
 * Follow the page at `href` and load its preview with `load`. A null href
 * turns it off. Call it while the component initialises.
 *
 * `key` turns an address into the page it leads to. When the address
 * changes but still leads to the same page, the preview already loaded stays
 * while the new address loads.
 */
export function neighborPreview<T>(
    href: () => string | null,
    load: (href: string) => Promise<T | null>,
    key: (href: string) => string = (h) => h,
): NeighborPreview<T> {
    let loaded = $state<{ key: string; data: T | null } | null>(null);

    $effect(() => {
        const current = href();
        if (!current) return;
        let live = true;
        // The load reads no state the effect should follow.
        void untrack(() => load(current)).then((data) => {
            if (live) loaded = { key: key(current), data };
        });
        return () => {
            live = false;
        };
    });

    // Checked on read, not reset in the effect: the effect runs after the
    // render, which would show the old preview for one frame.
    const data = $derived.by(() => {
        const current = href();
        if (!current || loaded === null) return null;
        return loaded.key === key(current) ? loaded.data : null;
    });
    return {
        get data() {
            return data;
        },
    };
}
