import { describe, expect, it } from 'vitest';
import {
    clampZoom,
    covers,
    detailRegion,
    MAX_ZOOM,
    MIN_ZOOM,
    scrollAfterZoom,
    settledZoom,
    stepZoom,
    wheelZoomFactor,
} from '#lib/zoom.ts';

describe('clampZoom', () => {
    it('keeps the zoom within its bounds', () => {
        expect(clampZoom(0.5)).toBe(MIN_ZOOM);
        expect(clampZoom(1.7)).toBe(1.7);
        expect(clampZoom(9)).toBe(MAX_ZOOM);
    });
});

describe('stepZoom', () => {
    it('goes to the next level up', () => {
        expect(stepZoom(1, 1)).toBe(1.25);
        expect(stepZoom(1.7, 1)).toBe(2);
        expect(stepZoom(3, 1)).toBe(MAX_ZOOM);
    });

    it('goes to the next level down', () => {
        expect(stepZoom(1.25, -1)).toBe(1);
        expect(stepZoom(1.7, -1)).toBe(1.5);
        expect(stepZoom(1, -1)).toBe(MIN_ZOOM);
    });
});

describe('settledZoom', () => {
    it('drops a zoom too small to be meant', () => {
        expect(settledZoom(1.05)).toBe(MIN_ZOOM);
    });

    it('keeps a real zoom', () => {
        expect(settledZoom(1.4)).toBe(1.4);
    });
});

describe('wheelZoomFactor', () => {
    it('zooms in on a wheel turned up', () => {
        expect(wheelZoomFactor(-10, 0)).toBeCloseTo(Math.exp(0.1));
    });

    it('caps a mouse wheel notch', () => {
        expect(wheelZoomFactor(-100, 0)).toBe(1.25);
        expect(wheelZoomFactor(3, 1)).toBe(0.8);
    });
});

describe('scrollAfterZoom', () => {
    it('keeps the point under the fingers in place', () => {
        const scroll = scrollAfterZoom(
            { x: 0, y: 100 },
            { x: 0, y: 0 },
            { x: 50, y: 50 },
            { x: 50, y: 50 },
            2,
        );
        // The sheet point at (50, 150) is now at (100, 300).
        expect(scroll).toEqual({ x: 50, y: 250 });
    });

    it('leaves the padding out of the scaling', () => {
        const scroll = scrollAfterZoom(
            { x: 0, y: 0 },
            { x: 24, y: 24 },
            { x: 24, y: 24 },
            { x: 24, y: 24 },
            2,
        );
        expect(scroll).toEqual({ x: 0, y: 0 });
    });

    it('pans along with the fingers', () => {
        const scroll = scrollAfterZoom(
            { x: 100, y: 100 },
            { x: 0, y: 0 },
            { x: 50, y: 50 },
            { x: 40, y: 30 },
            1,
        );
        expect(scroll).toEqual({ x: 110, y: 120 });
    });

    it('follows a sheet whose centring space shrinks as it grows', () => {
        // A 600 px sheet centred in a 1000 px port starts at 200. At twice
        // the size it fills the port and starts at 0.
        const scroll = scrollAfterZoom(
            { x: 0, y: 0 },
            { x: 200, y: 0 },
            { x: 500, y: 0 },
            { x: 500, y: 0 },
            2,
            { x: 0, y: 0 },
        );
        // The sheet point under x = 500 was 300 in; it is now 600 in.
        expect(scroll).toEqual({ x: 100, y: 0 });
    });
});

describe('detailRegion', () => {
    const page = { width: 2000, height: 3000 };

    it('adds a margin around the visible part', () => {
        const region = detailRegion(
            { x: 400, y: 400, width: 400, height: 600 },
            page,
            2,
            5_242_880,
        );
        expect(region).toEqual({
            x: 200,
            y: 100,
            width: 800,
            height: 1200,
            scale: 2,
        });
    });

    it('stops the margin at the edges of the page', () => {
        const region = detailRegion(
            { x: 0, y: 0, width: 400, height: 600 },
            page,
            2,
            5_242_880,
        );
        expect(region).toMatchObject({ x: 0, y: 0, width: 600, height: 900 });
    });

    it('drops the margin, then the resolution, under the ceiling', () => {
        const visible = { x: 500, y: 500, width: 1000, height: 1500 };
        const region = detailRegion(visible, page, 2, 5_242_880);
        expect(region).toMatchObject(visible);
        expect(region.scale).toBeCloseTo(Math.sqrt(5_242_880 / 1_500_000));
    });
});

describe('covers', () => {
    const outer = { x: 0, y: 0, width: 100, height: 100 };

    it('holds a region within it', () => {
        expect(covers(outer, { x: 10, y: 10, width: 90, height: 90.5 })).toBe(
            true,
        );
    });

    it('misses a region that runs past it', () => {
        expect(covers(outer, { x: 10, y: 10, width: 95, height: 50 })).toBe(
            false,
        );
    });
});
