import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { type ShareKind, shareUrl } from './share';

describe('shareUrl', () => {
    beforeEach(() => {
        vi.stubGlobal('window', {
            location: { origin: 'https://fanfaron.app' },
        });
    });

    afterEach(() => {
        vi.unstubAllGlobals();
    });

    // These addresses leave the app: they must keep working.
    it.for([
        ['event', 'https://fanfaron.app/e/K7', 'events'],
        ['piece', 'https://fanfaron.app/p/K7', 'partitions'],
        ['setlist', 'https://fanfaron.app/s/K7', 'partitions/setlists'],
        ['announcement', 'https://fanfaron.app/a/K7', 'announcements'],
    ] as const)(
        'links to the %s by its short code',
        ([kind, short, section]) => {
            const target = {
                slug: 'brass',
                kind: kind as ShareKind,
                id: 'id-1',
                title: 'Title',
            };
            expect(shareUrl({ ...target, code: 'K7' })).toBe(short);
            // A copy cached before the API sent the code: the page itself.
            expect(shareUrl(target)).toBe(
                `https://fanfaron.app/fanfare/brass/${section}/id-1`,
            );
        },
    );
});
