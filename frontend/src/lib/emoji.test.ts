import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('#lib/paraglide/runtime.js', () => ({
    getLocale: () => 'en',
}));

interface FakeEmoji {
    annotation: string;
    unicode: string;
    version: number;
    skins?: { tone: number; unicode: string; version: number }[];
}

const database = {
    found: [] as FakeEmoji[],
    tone: 0,
    counted: [] as string[],
    /** How many of the next databases fail to load their data. */
    failures: 0,
};

vi.mock('emoji-picker-element/database', () => ({
    default: class {
        async ready() {
            if (database.failures > 0) {
                database.failures--;
                throw new Error('offline');
            }
        }
        async close() {}
        async getEmojiBySearchQuery() {
            return database.found;
        }
        async getPreferredSkinTone() {
            return database.tone;
        }
        async incrementFavoriteEmojiCount(unicode: string) {
            database.counted.push(unicode);
        }
    },
}));

/** A canvas whose font draws in colour only the emojis given. */
function fakeCanvas(inColour: string[]) {
    let colour = '';
    let drawn = '';
    const context = {
        textBaseline: '',
        font: '',
        set fillStyle(value: string) {
            colour = value;
        },
        scale() {},
        fillText(text: string) {
            drawn = text;
        },
        getImageData() {
            if (inColour.includes(drawn)) return { data: [250, 200, 40, 255] };
            return {
                data: colour === '#000' ? [0, 0, 0, 255] : [255, 255, 255, 255],
            };
        },
    };
    return { createElement: () => ({ getContext: () => context }) };
}

const trumpet: FakeEmoji = {
    annotation: 'trumpet',
    unicode: '🎺',
    version: 0.6,
};
const party: FakeEmoji = {
    annotation: 'party popper',
    unicode: '🎉',
    version: 0.6,
};
const partying: FakeEmoji = {
    annotation: 'partying face',
    unicode: '🥳',
    version: 11,
};
const tongue: FakeEmoji = {
    annotation: 'face with tongue',
    unicode: '😛',
    version: 1,
};

beforeEach(() => {
    vi.resetModules();
    database.found = [];
    database.tone = 0;
    database.counted = [];
    database.failures = 0;
});

afterEach(() => {
    vi.unstubAllGlobals();
});

describe('the newest emojis a device can show', () => {
    it('is the newest version its font draws in colour', async () => {
        vi.stubGlobal('document', fakeCanvas(['🫠']));
        const { emojiSupportLevel } = await import('./emoji');
        expect(emojiSupportLevel()).toBe(14);
    });

    it('is every version when nothing can be measured', async () => {
        const { emojiSupportLevel } = await import('./emoji');
        expect(emojiSupportLevel()).toBe(18);
    });

    it('is every version when no emoji draws in colour', async () => {
        vi.stubGlobal('document', fakeCanvas([]));
        const { emojiSupportLevel } = await import('./emoji');
        expect(emojiSupportLevel()).toBe(18);
    });
});

describe('the emoji search', () => {
    it('lists first the emojis whose name starts with the words', async () => {
        database.found = [tongue, partying, party];
        const { searchEmoji } = await import('./emoji');
        expect(await searchEmoji('party')).toEqual([
            { unicode: '🥳', base: '🥳', name: 'partying face' },
            { unicode: '🎉', base: '🎉', name: 'party popper' },
            { unicode: '😛', base: '😛', name: 'face with tongue' },
        ]);
    });

    it('leaves out the emojis the device cannot show', async () => {
        vi.stubGlobal('document', fakeCanvas(['🤩']));
        database.found = [partying, party];
        const { searchEmoji } = await import('./emoji');
        expect(await searchEmoji('party')).toEqual([
            { unicode: '🎉', base: '🎉', name: 'party popper' },
        ]);
    });

    it('keeps the accents when it ranks the names', async () => {
        const bunnies = {
            annotation: 'femmes avec des oreilles de lapin',
            unicode: '👯‍♀️',
            version: 4,
        };
        const festive = {
            annotation: 'visage festif',
            unicode: '🥳',
            version: 11,
        };
        const fireworks = {
            annotation: 'feu d’artifice',
            unicode: '🎆',
            version: 0.6,
        };
        database.found = [bunnies, fireworks, festive];
        const { searchEmoji } = await import('./emoji');
        expect((await searchEmoji('fê')).map((emoji) => emoji.unicode)).toEqual(
            ['👯‍♀️', '🎆', '🥳'],
        );
        database.found = [festive, fireworks];
        expect(
            (await searchEmoji('Feu')).map((emoji) => emoji.unicode),
        ).toEqual(['🎆', '🥳']);
    });

    it('stops at the limit', async () => {
        database.found = [party, partying, tongue];
        const { searchEmoji } = await import('./emoji');
        expect(await searchEmoji('pa', 2)).toHaveLength(2);
    });

    it('gives the skin tone chosen in the picker', async () => {
        database.tone = 3;
        database.found = [
            {
                annotation: 'clapping hands',
                unicode: '👏',
                version: 0.6,
                skins: [
                    { tone: 1, unicode: '👏🏻', version: 1 },
                    { tone: 3, unicode: '👏🏽', version: 1 },
                ],
            },
            trumpet,
        ];
        const { searchEmoji } = await import('./emoji');
        expect(await searchEmoji('cl')).toEqual([
            { unicode: '👏🏽', base: '👏', name: 'clapping hands' },
            { unicode: '🎺', base: '🎺', name: 'trumpet' },
        ]);
    });

    it('tries again after data that failed to load', async () => {
        database.failures = 1;
        database.found = [trumpet];
        const { searchEmoji } = await import('./emoji');
        await expect(searchEmoji('tr')).rejects.toThrow('offline');
        expect(await searchEmoji('tr')).toEqual([
            { unicode: '🎺', base: '🎺', name: 'trumpet' },
        ]);
    });

    it('counts a picked emoji among the most used', async () => {
        const { countEmojiUse } = await import('./emoji');
        await countEmojiUse('🎺');
        expect(database.counted).toEqual(['🎺']);
    });
});
