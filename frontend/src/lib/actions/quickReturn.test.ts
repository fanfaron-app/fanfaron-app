import { describe, expect, it } from 'vitest';
import {
    type QuickReturnState,
    quickReturnStep,
    type ScrollGeometry,
} from './quickReturn';

/** A sheet several screens tall, read through a port with a 56px bar. */
function geometry(
    scrollTop: number,
    over: Partial<ScrollGeometry> = {},
): ScrollGeometry {
    return {
        scrollTop,
        scrollHeight: 4000,
        clientHeight: 800,
        chromeHeight: 56,
        ...over,
    };
}

const shown: QuickReturnState = { hidden: false, anchor: 0 };

describe('quickReturnStep', () => {
    it('ignores the slop that comes with a tap', () => {
        expect(quickReturnStep(shown, geometry(12))).toBe(shown);
    });

    it('takes the bar off screen once the gesture is a gesture', () => {
        expect(quickReturnStep(shown, geometry(300))).toEqual({
            hidden: true,
            anchor: 300,
        });
    });

    it('brings it back on the first move up', () => {
        const hidden = { hidden: true, anchor: 300 };

        expect(quickReturnStep(hidden, geometry(260))).toEqual({
            hidden: false,
            anchor: 260,
        });
    });

    it('measures the reversal from where the bar last answered', () => {
        // Three frames of an upward flick, none of them a gesture on its own:
        // read against the previous event they would each say nothing forever,
        // read against the anchor the third one answers.
        let state: QuickReturnState = { hidden: true, anchor: 300 };
        for (const scrollTop of [292, 284, 276]) {
            state = quickReturnStep(state, geometry(scrollTop));
        }

        expect(state).toEqual({ hidden: false, anchor: 276 });
    });

    it('keeps the bar at the top of the sheet', () => {
        const hidden = { hidden: true, anchor: 300 };

        expect(quickReturnStep(hidden, geometry(0))).toEqual({
            hidden: false,
            anchor: 0,
        });
        // An overscroll reports past the edge on the engines that rubber-band.
        expect(quickReturnStep(hidden, geometry(-20))).toEqual({
            hidden: false,
            anchor: 0,
        });
    });

    it('will not hide the bar within its own height of the end', () => {
        // 3200 is the last offset this port can hold, so hiding the bar here
        // would shorten the range under the reader and the clamp that follows
        // would read as a move upwards: the bar would flap.
        expect(quickReturnStep(shown, geometry(3180))).toEqual({
            hidden: false,
            anchor: 3180,
        });
    });

    it('still answers an upward flick from the end of the sheet', () => {
        // The refusal above re-anchors, so the way back out of the tail is the
        // same gesture as anywhere else.
        const tail = quickReturnStep(
            { hidden: true, anchor: 2000 },
            geometry(3180),
        );

        expect(quickReturnStep(tail, geometry(3140))).toEqual({
            hidden: false,
            anchor: 3140,
        });
    });

    it('leaves a sheet that barely overflows its port alone', () => {
        // 30px of range, less than the bar: hiding it would leave nothing to
        // scroll at all.
        const barely = { scrollHeight: 830, clientHeight: 800 };

        expect(quickReturnStep(shown, geometry(30, barely))).toEqual({
            hidden: false,
            anchor: 30,
        });
    });
});
