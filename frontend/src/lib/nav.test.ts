import { describe, expect, it } from 'vitest';
import {
    defaultScope,
    errorBackHref,
    homeHref,
    inAggregate,
    scopeEntries,
    scopeHref,
    setlistHref,
} from './nav';

describe('errorBackHref', () => {
    it('sends a failed detail back to its own list', () => {
        // The list is the part most likely to be on the device, and offline it
        // is what the musician was looking at a moment earlier.
        expect(
            errorBackHref(
                '/fanfare/les-copains/partitions/6d1f5c62-1f3a-4f0e-9a2b-8c7d0e5f1234',
            ),
        ).toBe('/fanfare/les-copains/partitions');
        expect(
            errorBackHref(
                '/fanfare/les-copains/events/6d1f5c62-1f3a-4f0e-9a2b-8c7d0e5f1234/edit',
            ),
        ).toBe('/fanfare/les-copains/events');
    });

    it('lands on the tab a detail was opened from, not the section', () => {
        expect(
            errorBackHref(
                '/fanfare/les-copains/partitions/setlists/6d1f5c62-1f3a-4f0e-9a2b-8c7d0e5f1234',
            ),
        ).toBe('/fanfare/les-copains/partitions/setlists');
        expect(
            errorBackHref(
                '/fanfare/all/expenses/by-event/6d1f5c62-1f3a-4f0e-9a2b-8c7d0e5f1234',
            ),
        ).toBe('/fanfare/all/expenses/by-event');
    });

    it('never points back at the page that just failed', () => {
        // The whole reason this exists: reloading was the only way out of the
        // error page, and offline it fails again for the same reason.
        expect(errorBackHref('/fanfare/les-copains/partitions')).toBe('/');
        expect(errorBackHref('/fanfare/les-copains/partitions/setlists')).toBe(
            '/',
        );
    });

    it('falls back to the app root outside a band', () => {
        expect(errorBackHref('/about')).toBe('/');
        expect(errorBackHref('/')).toBe('/');
        // A slug with nothing after it carries no section to go back to.
        expect(errorBackHref('/fanfare/les-copains')).toBe('/');
    });
});

describe('setlistHref', () => {
    it('opens a band setlist under its band', () => {
        expect(
            setlistHref({ isAll: false, slug: 'turbo', setlistId: 's1' }),
        ).toBe('/fanfare/turbo/partitions/setlists/s1');
    });

    it('keeps the all-bands scope and names the band in ?f', () => {
        expect(
            setlistHref({ isAll: true, slug: 'turbo', setlistId: 's1' }),
        ).toBe('/fanfare/all/partitions/setlists/s1?f=turbo');
    });

    it('asks for the setlist to be read', () => {
        expect(
            setlistHref({
                isAll: true,
                slug: 'turbo',
                setlistId: 's1',
                read: true,
            }),
        ).toBe('/fanfare/all/partitions/setlists/s1?f=turbo&read=1');
    });

    it('opens the edit page, keeping the band in ?f', () => {
        expect(
            setlistHref({
                isAll: true,
                slug: 'turbo',
                setlistId: 's1',
                edit: true,
            }),
        ).toBe('/fanfare/all/partitions/setlists/s1/edit?f=turbo');
    });
});

describe('scopeHref', () => {
    it('keeps the section in the other scope, without the filters', () => {
        expect(scopeHref('all', '/fanfare/band-a/events')).toBe(
            '/fanfare/all/events',
        );
        expect(scopeHref('band-b', '/fanfare/band-a/events/matrix')).toBe(
            '/fanfare/band-b/events/matrix',
        );
    });
});

describe('scopeEntries', () => {
    const bands = [
        { slug: 'band-a', role: 'MEMBER' },
        { slug: 'band-b', role: 'BOARD' },
        { slug: 'band-c', role: 'GUEST' },
    ];

    it('puts my bands first, then every band', () => {
        const entries = scopeEntries(bands, 'band-b', '/fanfare/band-b/events');
        expect(entries.map((e) => e.scope)).toEqual([
            'all',
            'band-a',
            'band-b',
            'band-c',
        ]);
        expect(entries[0].band).toBeNull();
        expect(entries.filter((e) => e.current).map((e) => e.scope)).toEqual([
            'band-b',
        ]);
    });

    it('keeps the section in each link', () => {
        const entries = scopeEntries(bands, 'all', '/fanfare/all/events');
        expect(entries.map((e) => e.href)).toEqual([
            '/fanfare/all/events',
            '/fanfare/band-a/events',
            '/fanfare/band-b/events',
            '/fanfare/band-c/events',
        ]);
        expect(entries[0].current).toBe(true);
    });

    it('leaves out my bands when the user plays in only one', () => {
        const entries = scopeEntries(
            [bands[0], bands[2]],
            'band-a',
            '/fanfare/band-a/activity',
        );
        expect(entries.map((e) => e.scope)).toEqual(['band-a', 'band-c']);
    });

    it('lists the demo band last, as one of my bands', () => {
        const entries = scopeEntries(
            [{ slug: 'demo', role: 'BOARD', is_demo: true }, bands[0]],
            'band-a',
            '/fanfare/band-a/activity',
        );
        expect(entries.map((e) => e.scope)).toEqual(['all', 'band-a', 'demo']);
    });
});

describe('defaultScope', () => {
    const demo = { slug: 'demo', role: 'BOARD', is_demo: true };

    it('counts the demo band in the aggregated scope', () => {
        expect(defaultScope([demo, { slug: 'band-a', role: 'MEMBER' }])).toBe(
            'all',
        );
    });

    it('prefers a real band to the demo band alone', () => {
        expect(defaultScope([demo])).toBe('demo');
        expect(defaultScope([demo, { slug: 'band-c', role: 'GUEST' }])).toBe(
            'band-c',
        );
    });
});

describe('homeHref', () => {
    const demo = { slug: 'demo', role: 'BOARD', is_demo: true };

    it('sends an account with no band of its own to the start page', () => {
        expect(homeHref([])).toBe('/start');
        expect(homeHref([demo])).toBe('/start');
    });

    it('opens the activity of the default scope', () => {
        expect(homeHref([{ slug: 'band-a', role: 'MEMBER' }])).toBe(
            '/fanfare/band-a/activity',
        );
        expect(homeHref([demo, { slug: 'band-a', role: 'MEMBER' }])).toBe(
            '/fanfare/all/activity',
        );
    });
});

describe('inAggregate', () => {
    it('counts the bands the user belongs to, the demo too', () => {
        expect(inAggregate({ slug: 'a', is_pending: false })).toBe(true);
        expect(inAggregate({ slug: 'b', is_pending: true })).toBe(false);
        expect(
            inAggregate({ slug: 'demo', is_pending: false, is_demo: true }),
        ).toBe(true);
    });
});
