import { describe, expect, it, vi } from 'vitest';
import { UploadTracker } from './upload-progress.svelte';

describe('UploadTracker', () => {
    it('stays invisible while an upload is quicker than the delay', () => {
        vi.useFakeTimers();
        const tracker = new UploadTracker();

        tracker.start();
        vi.advanceTimersByTime(100);
        tracker.reset();
        vi.advanceTimersByTime(1000);

        expect(tracker.visible).toBe(false);
        vi.useRealTimers();
    });

    it('shows itself once an upload outlives the delay', () => {
        vi.useFakeTimers();
        const tracker = new UploadTracker();

        tracker.start();
        vi.advanceTimersByTime(200);

        expect(tracker.visible).toBe(true);
        vi.useRealTimers();
    });

    it('reports a percentage only while bytes are moving', () => {
        const tracker = new UploadTracker();

        expect(tracker.percent).toBeNull();

        tracker.start();
        tracker.report({ loaded: 250, total: 1000 });

        expect(tracker.phase).toBe('uploading');
        expect(tracker.percent).toBe(25);
    });

    it('switches to processing on the last byte rather than sitting at 100%', () => {
        // xhr.upload reports what the network stack took, not what the server
        // did with it — the response is still on its way at this point.
        const tracker = new UploadTracker();

        tracker.start();
        tracker.report({ loaded: 1000, total: 1000 });

        expect(tracker.phase).toBe('processing');
        expect(tracker.percent).toBeNull();
    });

    it('clears everything on reset', () => {
        const tracker = new UploadTracker();
        tracker.start();
        tracker.report({ loaded: 500, total: 1000 });

        tracker.reset();

        expect(tracker.phase).toBe('idle');
        expect(tracker.loaded).toBe(0);
        expect(tracker.total).toBe(0);
        expect(tracker.visible).toBe(false);
    });
});
