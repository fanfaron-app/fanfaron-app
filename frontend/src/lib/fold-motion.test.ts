import { describe, expect, it, vi } from 'vitest';
import { animateHeight, FOLD_MS } from './fold-motion';

/** An element of a given height that records its animations. */
function element(height: number) {
    return { offsetHeight: height, animate: vi.fn() };
}

describe('animateHeight', () => {
    it('moves the height from what it was to what it is now', () => {
        const unfolded = element(400);
        animateHeight(unfolded as unknown as HTMLElement, 160);
        const [frames, options] = unfolded.animate.mock.calls[0];
        expect(frames[0].height).toBe('160px');
        expect(frames[1].height).toBe('400px');
        expect(frames[0].maxHeight).toBe('none');
        expect(options.duration).toBe(FOLD_MS);
    });

    it('opens and closes on different curves', () => {
        const unfolded = element(400);
        const folded = element(160);
        animateHeight(unfolded as unknown as HTMLElement, 160);
        animateHeight(folded as unknown as HTMLElement, 400);
        expect(unfolded.animate.mock.calls[0][1].easing).not.toBe(
            folded.animate.mock.calls[0][1].easing,
        );
    });

    it('does nothing when the height did not change', () => {
        const same = element(160);
        animateHeight(same as unknown as HTMLElement, 160);
        expect(same.animate).not.toHaveBeenCalled();
    });
});
