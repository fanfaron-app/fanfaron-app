import { describe, expect, it } from 'vitest';
import {
    CROP_SHARE,
    clampOffset,
    cropArea,
    drawPlan,
    outputSide,
    zoomRange,
} from './image-crop';

/** A stage of 400 screen pixels: the crop is 340 wide. */
const STAGE = 400;
const PHOTO = { width: 800, height: 600 };
const WIDE_LOGO = { width: 400, height: 100 };

describe('zoomRange', () => {
    it('starts an avatar filling the circle, its short side across it', () => {
        const { min, start, max } = zoomRange('avatar', PHOTO, STAGE);
        const area = cropArea(PHOTO, STAGE, { x: 0, y: 0 }, start);

        expect(area.width).toBeCloseTo(600);
        expect(min).toBe(start);
        expect(max).toBeCloseTo(start * 5);
    });

    it('starts a logo whole in the circle, its long side across it', () => {
        const { start } = zoomRange('logo', WIDE_LOGO, STAGE);

        expect(
            cropArea(WIDE_LOGO, STAGE, { x: 0, y: 0 }, start).width,
        ).toBeCloseTo(400);
    });

    it('lets a logo shrink to a third of the circle', () => {
        const { min, start } = zoomRange('logo', WIDE_LOGO, STAGE);

        expect(min).toBeCloseTo(start / 3);
    });

    it('enlarges a picture smaller than the stage to reach the circle', () => {
        // The stage never enlarges a picture at zoom 1: the zoom does it.
        const { start } = zoomRange('avatar', { width: 1, height: 1 }, STAGE);

        expect(start).toBeCloseTo(STAGE * CROP_SHARE);
    });
});

describe('clampOffset', () => {
    it('keeps a picture larger than the crop covering it', () => {
        const { start } = zoomRange('avatar', PHOTO, STAGE);
        // At the start the short side just fits: no room up or down, and
        // (800 − 600) / 2 photo pixels, at 0.5 on screen, sideways.
        const held = clampOffset({ x: 500, y: -500 }, PHOTO, STAGE, start);

        expect(held.x).toBeCloseTo(((800 - 600) / 2) * (340 / 600));
        expect(held.y).toBeCloseTo(0);
    });

    it('keeps a logo smaller than the crop inside it', () => {
        const { start } = zoomRange('logo', WIDE_LOGO, STAGE);
        // The logo spans the crop sideways and is a quarter of it high.
        const held = clampOffset({ x: 50, y: 500 }, WIDE_LOGO, STAGE, start);

        expect(held.x).toBeCloseTo(0);
        expect(held.y).toBeCloseTo((340 - 85) / 2);
    });

    it('leaves an offset that is in range alone', () => {
        const offset = { x: 10, y: 0 };

        expect(clampOffset(offset, PHOTO, STAGE, 2)).toEqual(offset);
    });
});

describe('cropArea', () => {
    it('follows the picture as it moves and zooms', () => {
        const { start } = zoomRange('avatar', PHOTO, STAGE);
        // Twice the zoom halves the area; moving the picture right by 34
        // screen pixels shows 30 photo pixels further left.
        const area = cropArea(PHOTO, STAGE, { x: 34, y: 0 }, start * 2);

        expect(area.width).toBeCloseTo(300);
        expect(area.x).toBeCloseTo(400 - 30 - 150);
        expect(area.y).toBeCloseTo(300 - 150);
    });
});

describe('outputSide', () => {
    it('keeps the crop at its own size', () => {
        expect(
            outputSide({ x: 0, y: 0, width: 300.4, height: 300.4 }, 512),
        ).toBe(300);
    });

    it('caps a large crop', () => {
        expect(outputSide({ x: 0, y: 0, width: 600, height: 600 }, 512)).toBe(
            512,
        );
    });

    it('never makes an empty square', () => {
        expect(outputSide({ x: 0, y: 0, width: 0.2, height: 0.2 }, 512)).toBe(
            1,
        );
    });
});

describe('drawPlan', () => {
    it('draws a crop inside the picture onto the whole square', () => {
        const plan = drawPlan(
            { x: 100, y: 0, width: 600, height: 600 },
            PHOTO,
            512,
        );

        expect(plan).toEqual({
            sx: 100,
            sy: 0,
            sw: 600,
            sh: 600,
            dx: 0,
            dy: 0,
            dw: 512,
            dh: 512,
        });
    });

    it('leaves the part past the picture empty', () => {
        // A wide logo whole in the square: transparent bands above and below.
        const plan = drawPlan(
            { x: 0, y: -150, width: 400, height: 400 },
            WIDE_LOGO,
            400,
        );

        expect(plan).toEqual({
            sx: 0,
            sy: 0,
            sw: 400,
            sh: 100,
            dx: 0,
            dy: 150,
            dw: 400,
            dh: 100,
        });
    });
});
