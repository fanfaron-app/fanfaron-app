import { SvelteSet } from 'svelte/reactivity';

/**
 * The images that failed to load, so their place can show a fallback. A new
 * key, such as a new avatar URL, gets a new try.
 */
export class FailedImages {
    #keys = new SvelteSet<string>();

    /** Whether the image under `key` failed to load. */
    has(key: string): boolean {
        return this.#keys.has(key);
    }

    /** The `onerror` handler of the <img> shown under `key`. */
    onerror(key: string): (event: Event) => void {
        return (event) => {
            // offlineImage clears the src of a reused <img>, which can fire
            // `error`. That is not a failure.
            if (!(event.currentTarget as HTMLImageElement).getAttribute('src'))
                return;
            this.#keys.add(key);
        };
    }
}
