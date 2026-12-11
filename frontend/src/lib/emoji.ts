/**
 * Emojis for the long text fields: the search behind ":" and the picker of
 * the toolbar. Both load on first use. The data of a language weighs about
 * 50 kB compressed, and stays in IndexedDB once fetched, offline too.
 */

import type Database from 'emoji-picker-element/database';
import type Picker from 'emoji-picker-element/picker';
import type { I18n, NativeEmoji } from 'emoji-picker-element/shared';
import { EMOJI_DATA } from '#lib/emoji-data.ts';
import { getLocale, type Locale } from '#lib/paraglide/runtime.js';

/** An emoji the search found. */
export interface EmojiMatch {
    /** The character, in the skin tone the person chose in the picker. */
    unicode: string;
    /** The character without a skin tone: the picker counts uses by it. */
    base: string;
    /** Its name in the app's language. */
    name: string;
}

// The picker has its own English words.
const PICKER_WORDS: Partial<Record<Locale, () => Promise<{ default: I18n }>>> =
    {
        de: () => import('emoji-picker-element/i18n/de.js'),
        es: () => import('emoji-picker-element/i18n/es.js'),
        fr: () => import('emoji-picker-element/i18n/fr.js'),
        it: () => import('emoji-picker-element/i18n/it.js'),
        nl: () => import('emoji-picker-element/i18n/nl.js'),
        'pt-PT': () => import('emoji-picker-element/i18n/pt_PT.js'),
    };

// One per language. The picker opens the same IndexedDB store, so the
// skin tone and the most used emojis are shared with it.
const databases = new Map<Locale, Promise<Database>>();

/** The emoji database of the app's language, ready to search. One that
 *  failed, offline before its first download for instance, is dropped: the
 *  library would keep the failure, and the next search tries again. */
function emojiDatabase(): Promise<Database> {
    const locale = getLocale();
    let database = databases.get(locale);
    if (!database) {
        database = import('emoji-picker-element/database').then(
            async ({ default: Database }) => {
                const made = new Database({
                    locale,
                    dataSource: EMOJI_DATA[locale],
                });
                try {
                    await made.ready();
                } catch (error) {
                    made.close().catch(() => {});
                    throw error;
                }
                return made;
            },
        );
        const kept = database;
        kept.catch(() => {
            if (databases.get(locale) === kept) databases.delete(locale);
        });
        databases.set(locale, database);
    }
    return database;
}

// The newest emoji of each Unicode version, newest first. The same test as
// emoji-picker-element's own, which it does not export: an emoji the font
// lacks draws as an empty box, or in black and white.
const PROBES: [string, number][] = [
    ['🫫', 18],
    ['🫪', 17],
    ['🫩', 16],
    ['🫨', 15.1],
    ['🫠', 14],
    ['🥲', 13.1],
    ['🥻', 12.1],
    ['🥰', 11],
    ['🤩', 5],
];

const FONT =
    '"Twemoji Mozilla","Apple Color Emoji","Segoe UI Emoji","Segoe UI Symbol","Noto Color Emoji","Android Emoji",sans-serif';

/** The colour of the first pixel of an emoji drawn in that colour. */
function firstPixel(emoji: string, colour: string): string | null {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const context = canvas.getContext('2d', { willReadFrequently: true });
    if (!context) return null;
    context.textBaseline = 'top';
    context.font = `100px ${FONT}`;
    context.fillStyle = colour;
    context.scale(0.01, 0.01);
    context.fillText(emoji, 0, 0);
    return [...context.getImageData(0, 0, 1, 1).data].join(',');
}

/** Whether the font draws the emoji in its own colours. */
function drawsInColour(emoji: string): boolean {
    const onBlack = firstPixel(emoji, '#000');
    const onWhite = firstPixel(emoji, '#fff');
    return (
        onBlack !== null && onBlack === onWhite && !onBlack.startsWith('0,0,0,')
    );
}

let supported: number | undefined;

/** The newest emoji version this device can show. Without a canvas, all of
 *  them: a few empty boxes are better than no emoji at all. */
export function emojiSupportLevel(): number {
    if (supported === undefined) {
        supported = PROBES[0][1];
        try {
            const probe = PROBES.find(([emoji]) => drawsInColour(emoji));
            if (probe) supported = probe[1];
        } catch {
            // A canvas blocked against fingerprinting: keep them all.
        }
    }
    return supported;
}

/** The emojis whose name or keywords start with the words typed, those
 *  whose name starts with them first, then in the Unicode order. */
export async function searchEmoji(
    query: string,
    limit = 8,
): Promise<EmojiMatch[]> {
    const database = await emojiDatabase();
    const [found, tone] = await Promise.all([
        database.getEmojiBySearchQuery(query),
        database.getPreferredSkinTone(),
    ]);
    const level = emojiSupportLevel();
    // Accents count, as in the search itself: "fê" is not the start of
    // "femmes".
    const typed = query.toLocaleLowerCase();
    const named = (emoji: NativeEmoji) =>
        emoji.annotation.toLocaleLowerCase().startsWith(typed) ? 0 : 1;
    return found
        .filter(
            (emoji): emoji is NativeEmoji =>
                'unicode' in emoji && emoji.version <= level,
        )
        .sort((a, b) => named(a) - named(b))
        .slice(0, limit)
        .map((emoji) => ({
            unicode:
                emoji.skins?.find(
                    (skin) => skin.tone === tone && skin.version <= level,
                )?.unicode ?? emoji.unicode,
            base: emoji.unicode,
            name: emoji.annotation,
        }));
}

/** Count an emoji picked from the search among the picker's most used,
 *  by its character without a skin tone. */
export async function countEmojiUse(unicode: string): Promise<void> {
    const database = await emojiDatabase();
    await database.incrementFavoriteEmojiCount(unicode);
}

/** A picker in the app's language, on the same data as the search. */
export async function createEmojiPicker(): Promise<Picker> {
    const locale = getLocale();
    const [{ default: Picker }, words] = await Promise.all([
        import('emoji-picker-element/picker'),
        PICKER_WORDS[locale]?.(),
    ]);
    // No key at all in English: an `i18n: undefined` would replace the
    // picker's own words, and it would draw nothing.
    return new Picker({
        locale,
        dataSource: EMOJI_DATA[locale],
        ...(words && { i18n: words.default }),
    });
}
