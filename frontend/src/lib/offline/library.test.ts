import { describe, expect, it } from 'vitest';
import { countByInstrument, listsVersion, manifestOutcome } from './library';

describe('manifestOutcome', () => {
    it('reads a refusal as access that is gone', () => {
        // These two are the only answers that cost this device its files: the
        // sheet music was downloaded on the strength of a membership, and the
        // sync is the only moment the app ever asks the server about a band it
        // may no longer see.
        expect(manifestOutcome(403)).toBe('revoked');
        expect(manifestOutcome(404)).toBe('revoked');
    });

    it('never reads a failure as access that is gone', () => {
        // A library is the one thing the app stores that it cannot silently
        // re-download, so everything that says nothing about access has to
        // leave it alone — an expired session most of all, which is a login
        // away from being fine.
        for (const status of [401, 429, 500, 502, 503, 0]) {
            expect(manifestOutcome(status)).toBe('failed');
        }
    });

    it('reads a success as a manifest to apply', () => {
        expect(manifestOutcome(200)).toBe('ok');
    });
});

describe('countByInstrument', () => {
    it('counts a shared part for each of its instruments', () => {
        const counts = countByInstrument(
            [
                { url: 'a', instrumentIds: ['trumpet', 'clarinet'] },
                { url: 'b', instrumentIds: ['trumpet'] },
            ],
            () => false,
        );
        expect(counts).toEqual({
            trumpet: { done: 0, total: 2 },
            clarinet: { done: 0, total: 1 },
        });
    });

    it('starts with the files the device already holds', () => {
        const counts = countByInstrument(
            [
                { url: 'a', instrumentIds: ['trumpet'] },
                { url: 'b', instrumentIds: ['trumpet'] },
            ],
            (url) => url === 'a',
        );
        expect(counts.trumpet).toEqual({ done: 1, total: 2 });
    });
});

describe('listsVersion', () => {
    const piece = (id: string, updated_at: string, is_active = true) => ({
        id,
        updated_at,
        is_active,
        files: [],
    });

    it('ignores the order of the pieces', async () => {
        expect(await listsVersion([piece('a', '1'), piece('b', '1')])).toBe(
            await listsVersion([piece('b', '1'), piece('a', '1')]),
        );
    });

    it('changes when a piece is added, edited or archived', async () => {
        const before = await listsVersion([piece('a', '1')]);
        expect(await listsVersion([piece('a', '1'), piece('b', '1')])).not.toBe(
            before,
        );
        expect(await listsVersion([piece('a', '2')])).not.toBe(before);
        expect(await listsVersion([piece('a', '1', false)])).not.toBe(before);
    });
});
