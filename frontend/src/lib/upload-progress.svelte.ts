// Progress state for one upload, shared by the form that submits it and the
// bar that draws it. One instance per submitting form or dropzone, hence a
// factory rather than the module-level $state the other stores use.
import { formatBytes } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';
import type { UploadProgress } from '#lib/upload.ts';

export type UploadPhase = 'idle' | 'preparing' | 'uploading' | 'processing';

/** Matches the navigation bar in +layout.svelte: below this, a fast upload
 * would flash a progress bar for nothing. */
const SHOW_AFTER_MS = 150;

export class UploadTracker {
    phase = $state<UploadPhase>('idle');
    loaded = $state(0);
    total = $state(0);
    /** Held back briefly so a quick upload shows nothing at all. */
    visible = $state(false);

    #timer: ReturnType<typeof setTimeout> | undefined;

    /** 0–100, or null while there is nothing measurable to show. */
    get percent(): number | null {
        if (this.phase !== 'uploading' || this.total === 0) return null;
        return Math.round((this.loaded / this.total) * 100);
    }

    /** Shrinking and re-encoding images happens before a single byte is sent,
     * and on a phone it is not instant. */
    prepare(): void {
        this.#enter('preparing');
    }

    start(): void {
        this.loaded = 0;
        this.total = 0;
        this.#enter('uploading');
    }

    /** Hand this to apiUpload. */
    report = ({ loaded, total }: UploadProgress): void => {
        this.loaded = loaded;
        this.total = total;
        // xhr.upload reports what the network stack has accepted, not what the
        // server has processed — the last byte leaves well before the response
        // comes back, and the backend still has images to re-encode and objects
        // to write. Without this switch the bar sits at 100% looking frozen.
        this.phase = loaded >= total ? 'processing' : 'uploading';
    };

    reset(): void {
        clearTimeout(this.#timer);
        this.#timer = undefined;
        this.phase = 'idle';
        this.visible = false;
        this.loaded = 0;
        this.total = 0;
    }

    #enter(phase: UploadPhase): void {
        this.phase = phase;
        if (this.visible || this.#timer) return;
        this.#timer = setTimeout(() => {
            this.#timer = undefined;
            // A phase that ended during the delay must not light the bar up
            // after the fact.
            if (this.phase !== 'idle') this.visible = true;
        }, SHOW_AFTER_MS);
    }
}

/** Wording for the current phase, shared by both ways of drawing a tracker.
 *
 * Both ends of an upload are unmeasurable: shrinking images happens before the
 * first byte, and the server's own work after the last one. Only the middle
 * carries a number. */
export function uploadLabel(tracker: UploadTracker): string {
    if (tracker.phase === 'preparing') return m.upload_preparing();
    if (tracker.phase === 'processing') return m.upload_processing();
    return m.upload_progress({
        loaded: formatBytes(tracker.loaded),
        total: formatBytes(tracker.total),
    });
}
