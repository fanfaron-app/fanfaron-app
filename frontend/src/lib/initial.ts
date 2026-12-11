import { getLocale } from '#lib/paraglide/runtime.js';

/** Splits text into the characters a reader sees, where the browser can. */
let graphemes: Intl.Segmenter | null | undefined;

/** The first character a reader sees in the text. Without Intl.Segmenter
 *  (Firefox before 125), a code point: an emoji stays whole, a flag does not. */
function firstCharacter(text: string): string {
    if (graphemes === undefined) {
        graphemes =
            typeof Intl.Segmenter === 'function'
                ? new Intl.Segmenter(getLocale(), { granularity: 'grapheme' })
                : null;
    }
    if (graphemes === null) return Array.from(text)[0] ?? '';
    const first = graphemes.segment(text)[Symbol.iterator]().next();
    return first.done ? '' : first.value.segment;
}

/**
 * The letter that stands for a band or a person without a picture: the first
 * character of the name, in upper case in the app's language. An emoji or a
 * flag stays whole.
 */
export function initial(name: string): string {
    return firstCharacter(name.trim()).toLocaleUpperCase(getLocale());
}
