/**
 * Text edits behind the formatting toolbar and the "#" citations of a long
 * text field. Each function reads the field's value and selection and returns
 * the edit to make, so the component can apply it in a way that keeps undo.
 */

import { foldText } from '#lib/search.ts';

/** A text field's value and selection. */
export interface TextState {
    value: string;
    start: number;
    end: number;
}

/** Replace `from`–`to` with `insert`, then select `selectStart`–`selectEnd`. */
export interface TextEdit {
    from: number;
    to: number;
    insert: string;
    selectStart: number;
    selectEnd: number;
}

/** What a citation points to. */
export type CitationKind = 'piece' | 'setlist' | 'event' | 'member';

const WORD_CHAR = /[\p{L}\p{N}_'’-]/u;

/** The selection without the spaces at its ends. A double tap on a phone
 *  often takes the space after the word, and `**word **` is not bold. */
function trimmed({ value, start, end }: TextState): [number, number] {
    while (start < end && /\s/.test(value[start])) start++;
    while (end > start && /\s/.test(value[end - 1])) end--;
    return [start, end];
}

/** The word around the caret, or an empty range when there is none. */
function wordAt(value: string, caret: number): [number, number] {
    let start = caret;
    let end = caret;
    while (start > 0 && WORD_CHAR.test(value[start - 1])) start--;
    while (end < value.length && WORD_CHAR.test(value[end])) end++;
    return [start, end];
}

/** How many `*` touch the range, on its left and on its right. */
function starsAround(value: string, start: number, end: number): number {
    let left = 0;
    while (value[start - 1 - left] === '*') left++;
    let right = 0;
    while (value[end + right] === '*') right++;
    return Math.min(left, right);
}

/** Bold (`**`) or italic (`*`) on the selection, or off when it has it
 *  already. Without a selection, the word under the caret is used. */
export function toggleMark(state: TextState, mark: '**' | '*'): TextEdit {
    let [start, end] = trimmed(state);
    if (start === end) [start, end] = wordAt(state.value, state.start);
    const { value } = state;
    const size = mark.length;
    if (start === end) {
        // Nothing to wrap: write the two marks and put the caret between.
        return {
            from: start,
            to: end,
            insert: mark + mark,
            selectStart: start + size,
            selectEnd: start + size,
        };
    }
    const text = value.slice(start, end);
    // The selection may hold the marks itself: "**bold**" selected whole.
    if (
        text.length > 2 * size &&
        text.startsWith(mark) &&
        text.endsWith(mark) &&
        (size === 2 || !text.startsWith('**') || text.startsWith('***'))
    ) {
        const inner = text.slice(size, -size);
        return {
            from: start,
            to: end,
            insert: inner,
            selectStart: start,
            selectEnd: start + inner.length,
        };
    }
    const stars = starsAround(value, start, end);
    // One star is italic, two are bold, three are both.
    const has = mark === '**' ? stars >= 2 : stars === 1 || stars >= 3;
    if (has) {
        return {
            from: start - size,
            to: end + size,
            insert: text,
            selectStart: start - size,
            selectEnd: end - size,
        };
    }
    return {
        from: start,
        to: end,
        insert: mark + text + mark,
        selectStart: start + size,
        selectEnd: end + size,
    };
}

const LIST_ITEM = /^\s*[-*+] /;

/** Turn the lines the selection touches into a bulleted list, or back into
 *  plain lines when they all are list items already. */
export function toggleList({ value, start, end }: TextState): TextEdit {
    // lastIndexOf reads a negative start as 0, and would find a leading "\n".
    const from = start === 0 ? 0 : value.lastIndexOf('\n', start - 1) + 1;
    // A selection that ends at the start of a line does not take that line.
    const last = end > start && value[end - 1] === '\n' ? end - 1 : end;
    const lineEnd = value.indexOf('\n', last);
    const to = lineEnd === -1 ? value.length : lineEnd;
    const lines = value.slice(from, to).split('\n');
    const filled = lines.filter((line) => line.trim() !== '');
    const isList =
        filled.length > 0 && filled.every((line) => LIST_ITEM.test(line));
    const next = lines.map((line) => {
        if (isList) return line.replace(LIST_ITEM, '');
        if (line.trim() === '' && lines.length > 1) return line;
        return `- ${line}`;
    });
    const insert = next.join('\n');
    if (start === end && lines.length === 1) {
        // A caret moves with the text of its line.
        const caret = Math.max(from, start + insert.length - (to - from));
        return { from, to, insert, selectStart: caret, selectEnd: caret };
    }
    return {
        from,
        to,
        insert,
        selectStart: from,
        selectEnd: from + insert.length,
    };
}

/** Make the selection a link and leave the caret where the address goes. A
 *  selected address becomes the target, with the caret on the link text. */
export function insertLink(state: TextState): TextEdit {
    const [start, end] = trimmed(state);
    const text = state.value.slice(start, end);
    if (/^https?:\/\/\S+$/i.test(text)) {
        return {
            from: start,
            to: end,
            insert: `[](${text})`,
            selectStart: start + 1,
            selectEnd: start + 1,
        };
    }
    const insert = `[${text}]()`;
    const caret = text ? start + insert.length - 1 : start + 1;
    return {
        from: start,
        to: end,
        insert,
        selectStart: caret,
        selectEnd: caret,
    };
}

/** A "#", an "@" or a ":" being typed before the caret, with the words
 *  after it. */
export interface Trigger {
    /** Where the "#", the "@" or the ":" is. */
    start: number;
    /** "#" cites a piece, a setlist or an event, "@" a musician, and ":"
     *  looks for an emoji. */
    symbol: '#' | '@' | ':';
    query: string;
}

// Up to 40 characters after the "#", on the same line. Spaces are allowed so
// "#seven nation" still searches, but not two in a row.
const TRIGGER = /(?:^|[\s(])([#@])((?:[^\s#@[\]()]| (?! ))*)$/;

// An emoji's name runs to the caret with no space: a ":" followed by a space,
// as French writes it ("Note : …"), is punctuation.
const EMOJI_TRIGGER = /(?:^|[\s(])(:)([\p{L}\p{N}_'’+-]*)$/u;

/** The "#", "@" or ":" the caret is in, if any. One that opens a heading
 *  ("# Title") or sits in a word ("C#", "ann@example.org", "18:30",
 *  "https://") is not one. */
export function findTrigger(value: string, caret: number): Trigger | null {
    const line = value.slice(value.lastIndexOf('\n', caret - 1) + 1, caret);
    // The one nearest the caret: in "room #1 :tada", the ":" is being typed.
    const citing = TRIGGER.exec(line);
    const emoji = EMOJI_TRIGGER.exec(line);
    const match =
        emoji && (!citing || emoji.index > citing.index) ? emoji : citing;
    if (!match) return null;
    const symbol = match[1] as Trigger['symbol'];
    const query = match[2];
    if (query.length > 40 || query.startsWith(' ')) return null;
    return { start: caret - query.length - 1, symbol, query };
}

/** Whether a name answers what was typed after the "#". */
export function matches(name: string, query: string): boolean {
    return foldText(name).includes(foldText(query.trim()));
}

const SECTION: Record<CitationKind, string> = {
    piece: 'partitions',
    setlist: 'partitions/setlists',
    event: 'events',
    member: 'settings/members',
};

/** The page of a cited item. */
export function citationPath(
    kind: CitationKind,
    band: string,
    id: string,
): string {
    return `/fanfare/${band}/${SECTION[kind]}/${id}`;
}

const KIND_OF = Object.fromEntries(
    Object.entries(SECTION).map(([kind, section]) => [section, kind]),
) as Record<string, CitationKind>;

// The page of a cited item, and nothing after it. The longest sections come
// first, so "partitions/setlists" is not read as "partitions".
const CITATION = new RegExp(
    `^/fanfare/([a-z0-9-]+)/(${Object.keys(KIND_OF)
        .sort((a, b) => b.length - a.length)
        .join('|')})/([0-9a-f-]{36})$`,
);

/** What a link points to when it cites an item of a band. */
export function citationKind(href: string): CitationKind | null {
    return citation(href)?.kind ?? null;
}

/** The band, kind and id of the item a link cites. */
export function citation(
    href: string,
): { band: string; kind: CitationKind; id: string } | null {
    const match = CITATION.exec(href);
    if (!match) return null;
    return { band: match[1], kind: KIND_OF[match[2]], id: match[3] };
}

/** Replace the typed "#query" with a Markdown link to the item. */
export function citationEdit(
    value: string,
    trigger: Trigger,
    caret: number,
    label: string,
    path: string,
): TextEdit {
    // Escaped so a title with brackets or stars stays the link's text.
    const text = label.replace(/([\\[\]*_`])/g, '\\$1');
    const after = value[caret];
    const space = after === undefined || !/[\s.,;:!?)]/.test(after) ? ' ' : '';
    const insert = `[${text}](${path})${space}`;
    const caretAt = trigger.start + insert.length;
    return {
        from: trigger.start,
        to: caret,
        insert,
        selectStart: caretAt,
        selectEnd: caretAt,
    };
}

/** How a piece of the text shows in the field: a Markdown mark, the address
 *  of a link, the label of a cited item or of a link, a "#" being typed. */
export type Highlight = 'mark' | 'address' | 'cite' | 'link' | 'trigger';

/** A run of text that shows the same way. */
export interface Segment {
    text: string;
    kind: Highlight | null;
}

// Close enough for colours: a mismatch only paints a character grey.
const LINK_SOURCE = /\[((?:\\.|[^\]\\\n])*)\]\(([^)\s]*)\)/g;
const EMPHASIS = /(\*\*|\*)(?=[^\s*])([^\n]*?[^\s*\\])\1/g;
const BULLET = /^[ \t]*[-*+](?= )/gm;
const HEADING = /^#{1,6}(?= )/gm;

/** Cut the text into runs to colour in the field. Only colours and
 *  backgrounds change, never the width of a character: the caret of the real
 *  field, drawn under them, has to stay in place. */
export function highlight(
    text: string,
    trigger?: { start: number; end: number },
): Segment[] {
    const kinds: (Highlight | null)[] = new Array(text.length).fill(null);
    const paint = (from: number, to: number, kind: Highlight) => {
        for (let i = from; i < to; i++) kinds[i] = kind;
    };
    for (const match of text.matchAll(BULLET)) {
        const end = match.index + match[0].length;
        paint(end - 1, end, 'mark');
    }
    for (const match of text.matchAll(HEADING)) {
        paint(match.index, match.index + match[0].length, 'mark');
    }
    for (const match of text.matchAll(EMPHASIS)) {
        const size = match[1].length;
        const end = match.index + match[0].length;
        paint(match.index, match.index + size, 'mark');
        paint(end - size, end, 'mark');
    }
    for (const match of text.matchAll(LINK_SOURCE)) {
        const start = match.index;
        const labelEnd = start + 1 + match[1].length;
        const cited = citationKind(match[2]) !== null;
        paint(start, start + 1, 'mark');
        paint(start + 1, labelEnd, cited ? 'cite' : 'link');
        paint(labelEnd, start + match[0].length, cited ? 'address' : 'mark');
    }
    if (trigger) paint(trigger.start, trigger.end, 'trigger');
    const segments: Segment[] = [];
    for (let i = 0; i < text.length; i++) {
        const last = segments.at(-1);
        if (last && last.kind === kinds[i]) last.text += text[i];
        else segments.push({ text: text[i], kind: kinds[i] });
    }
    return segments;
}
