import { afterEach, describe, expect, it, vi } from 'vitest';
import { buildMapUrl } from './map';

const userAgents = {
    android:
        'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36',
    linux: 'Mozilla/5.0 (X11; Linux x86_64; rv:144.0) Gecko/20100101 Firefox/144.0',
    iphone: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1',
    // iPadOS sends the same user agent as a Mac.
    ipad: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Safari/605.1.15',
};

/** Pretend the page runs with this user agent. */
function onDevice(userAgent: string) {
    vi.stubGlobal('navigator', { userAgent });
}

afterEach(() => {
    vi.unstubAllGlobals();
});

describe('buildMapUrl', () => {
    it('returns nothing without a location or coordinates', () => {
        onDevice(userAgents.android);
        expect(buildMapUrl(null, null, null)).toBeNull();
        expect(buildMapUrl('', 44.8, null)).toBeNull();
    });

    it.each([userAgents.android, userAgents.linux])(
        'gives a geo: address search outside Apple devices (%s)',
        (userAgent) => {
            onDevice(userAgent);
            expect(buildMapUrl('Le Yack, Bègles', null, null)).toBe(
                'geo:0,0?q=Le%20Yack%2C%20B%C3%A8gles',
            );
        },
    );

    it('puts the coordinates in the geo: path and the place as a label', () => {
        onDevice(userAgents.android);
        expect(buildMapUrl('Le Yack', 44.8, -0.55)).toBe(
            'geo:44.8,-0.55?q=44.8,-0.55(Le%20Yack)',
        );
        expect(buildMapUrl(null, 44.8, -0.55)).toBe(
            'geo:44.8,-0.55?q=44.8,-0.55',
        );
    });

    it('keeps parentheses out of the geo: label', () => {
        onDevice(userAgents.android);
        expect(buildMapUrl('Salle (Bègles)', 44.8, -0.55)).toBe(
            'geo:44.8,-0.55?q=44.8,-0.55(Salle%20B%C3%A8gles)',
        );
    });

    it.each([userAgents.iphone, userAgents.ipad])(
        'opens Apple Maps on Apple devices, which ignore geo: (%s)',
        (userAgent) => {
            onDevice(userAgent);
            expect(buildMapUrl('Le Yack, Bègles', null, null)).toBe(
                'https://maps.apple.com/?q=Le%20Yack%2C%20B%C3%A8gles',
            );
            expect(buildMapUrl('Le Yack', 44.8, -0.55)).toBe(
                'https://maps.apple.com/?q=Le%20Yack&ll=44.8,-0.55',
            );
            expect(buildMapUrl(null, 44.8, -0.55)).toBe(
                'https://maps.apple.com/?q=44.8%2C-0.55&ll=44.8,-0.55',
            );
        },
    );
});
