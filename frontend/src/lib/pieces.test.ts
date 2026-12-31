import { describe, expect, it } from 'vitest';
import { guessInstruments } from '#lib/pieces.ts';

const lineUp = [
    { id: 'tp', kind: 'TRUMPET' },
    { id: 'tb', kind: 'TROMBONE' },
];

describe('guessInstruments', () => {
    it('finds an instrument named in another language', () => {
        expect(guessInstruments('Zombie - Posaune.pdf', lineUp)).toEqual({
            ids: ['tb'],
            kinds: [],
        });
    });

    it('finds an abbreviation', () => {
        expect(guessInstruments('Zombie - Tpt 1.pdf', lineUp).ids).toEqual([
            'tp',
        ]);
    });

    it('gives an instrument off the line-up by kind', () => {
        expect(guessInstruments('Zombie - Full score.pdf', lineUp)).toEqual({
            ids: [],
            kinds: ['CONDUCTOR'],
        });
    });

    it('finds nothing in a name without an instrument', () => {
        expect(guessInstruments('Zombie.pdf', lineUp)).toEqual({
            ids: [],
            kinds: [],
        });
    });

    it('does not take a word inside another for a name', () => {
        expect(
            guessInstruments('Clarke - Trumpeter Lullaby.pdf', lineUp).ids,
        ).toEqual([]);
    });

    it('gives a name inside a longer one to the longer one', () => {
        expect(guessInstruments('Zombie - Trombone basse.pdf', lineUp)).toEqual(
            { ids: [], kinds: ['BASS_TROMBONE'] },
        );
        expect(guessInstruments('Zombie - Bass trombone.pdf', lineUp)).toEqual({
            ids: [],
            kinds: ['BASS_TROMBONE'],
        });
    });

    it('finds both when each is named on its own', () => {
        expect(
            guessInstruments('Zombie - Trombone 1, Trombone basse.pdf', lineUp),
        ).toEqual({ ids: ['tb'], kinds: ['BASS_TROMBONE'] });
    });
});
