import { isRedirect } from '@sveltejs/kit';
import { expect, it } from 'vitest';
import type { FeatureFlags } from '#lib/features.ts';
import { requireBoard, requireFeature } from './route-guards';

/** The URL the guard sends to, or null when it lets the page show. */
function sentTo(guard: () => void): string | null {
    try {
        guard();
        return null;
    } catch (e) {
        if (isRedirect(e)) return e.location;
        throw e;
    }
}

const band = { expenses_enabled: false } as FeatureFlags;

it('lets a board member through', () => {
    expect(sentTo(() => requireBoard({ is_board: true }, '/away'))).toBeNull();
});

it('sends away a musician off the board, or none at all', () => {
    expect(sentTo(() => requireBoard({ is_board: false }, '/away'))).toBe(
        '/away',
    );
    expect(sentTo(() => requireBoard(undefined, '/away'))).toBe('/away');
});

it('sends away when the band turned the feature off', () => {
    expect(sentTo(() => requireFeature(band, 'expenses', '/away'))).toBe(
        '/away',
    );
    expect(
        sentTo(() =>
            requireFeature(
                { ...band, expenses_enabled: true },
                'expenses',
                '/away',
            ),
        ),
    ).toBeNull();
});

it('sends away when there is no band', () => {
    expect(sentTo(() => requireFeature(undefined, 'expenses', '/away'))).toBe(
        '/away',
    );
});
