import { type CountryCode, findPhoneNumbersInText } from 'libphonenumber-js';
import {
    Marked,
    marked,
    Renderer,
    type RendererObject,
    type Token,
    type TokenizerAndRendererExtension,
    type Tokens,
} from 'marked';
import { citationKind } from '#lib/rich-text.ts';

/** A phone number spotted in the middle of a sentence. */
interface PhoneToken extends Tokens.Generic {
    type: 'phone';
    raw: string;
    text: string;
    href: string;
}

// Where marked may cut plain text to give the phone tokenizer another chance.
// Deliberately looser than a real number — a wrong guess only costs a retry —
// but it does honour the left boundary, so digits glued to a path or an address
// ("example.org/0612345678", "user@0612345678") never open a candidate.
const PHONE_START = /(^|[^\w@./-])([+(]?\d[\d\s.\-/()]{6,})/;

// Enough for the longest number a human writes, prefix and separators included.
// findPhoneNumbersInText scans whatever it is given, and the candidate always
// starts at 0 here, so there is nothing to gain from handing it the whole text.
const SCAN_WINDOW = 64;

// What a phone number may be made of. Both a safety net — the rendered text
// goes into an href-bearing tag — and a last filter against oddities.
const PHONE_CHARS = /^[\d\s+().\-/]+$/;

/** Turn phone numbers into `tel:` links, which no Markdown flavour does.
 *  URLs and emails need no help: GFM autolinks them already. */
function phoneExtension(region: CountryCode): TokenizerAndRendererExtension {
    return {
        name: 'phone',
        level: 'inline',
        start(src: string) {
            const match = PHONE_START.exec(src);
            return match ? match.index + match[1].length : undefined;
        },
        tokenizer(src: string, tokens) {
            // Inside a link label, a second <a> would nest in the first.
            if (this.lexer.state.inLink) return undefined;
            // marked retries a tokenizer at every position it advances to, not
            // only at the ones start() proposes, so the number would be read
            // out of a text that starts mid-word. Handing libphonenumber the
            // character just before restores the boundary it reasons on:
            // without it the tail of an IBAN passes for a number of its own.
            const before = tokens.at(-1)?.raw.slice(-1) ?? '';
            const [found] = findPhoneNumbersInText(
                before + src.slice(0, SCAN_WINDOW),
                region,
            );
            if (!found || found.startsAt !== before.length) return undefined;
            const raw = src.slice(0, found.endsAt - before.length);
            if (!PHONE_CHARS.test(raw)) return undefined;
            return {
                type: 'phone',
                raw,
                text: raw,
                href: found.number.number,
            } satisfies PhoneToken;
        },
        renderer(token) {
            const phone = token as PhoneToken;
            // Written as the author wrote it: this is their text, not a field
            // we get to reformat. Only the href is normalised, to E.164.
            return `<a href="tel:${phone.href}">${phone.text}</a>`;
        },
    };
}

// marked copies renderer overrides onto its own instance with a for…in, which
// skips the methods a class keeps on its prototype. Hence a plain object, and
// an explicit call to the stock renderer where `super` would have done.
const stock = new Renderer();

const renderer: RendererObject = {
    /** Send outbound links to a new tab. In the mobile webview, navigating in
     *  place would swallow the app with no way back. */
    link(token: Tokens.Link): string {
        const html = stock.link.call(this as Renderer, token);
        // The stock renderer falls back to the bare text when it rejects the
        // URL, so the guard belongs on the rendered tag, not on the token.
        if (!html.startsWith('<a ')) return html;
        // A piece, a setlist or an event cited with "#" shows as a pill.
        const kind = citationKind(token.href);
        if (kind) return html.replace('<a ', `<a data-cite="${kind}" `);
        if (!/^https?:/i.test(token.href)) return html;
        return html.replace(
            '<a ',
            '<a target="_blank" rel="noopener noreferrer" ',
        );
    },
};

// One instance per region, since the extension closes over it. In practice the
// map holds a single entry for the lifetime of the app.
const byRegion = new Map<string, Marked>();

function rendererFor(region: string): Marked {
    const cached = byRegion.get(region);
    if (cached) return cached;
    const instance = new Marked({
        renderer,
        // A line break typed in a text area stays one: people write notes and
        // lists line by line, not in Markdown paragraphs.
        breaks: true,
        extensions: [phoneExtension(region as CountryCode)],
    });
    byRegion.set(region, instance);
    return instance;
}

/** Render user-written text to HTML: Markdown marks, plus links for URLs,
 *  emails and phone numbers. A bare national number ("06 12 34 56 78") only
 *  parses against a region, hence the second argument. The result is unsafe
 *  until sanitised. */
export function renderUserText(content: string, region: string): string {
    return rendererFor(region).parse(content, { async: false }) as string;
}

// Tokens that stand on their own lines: a space keeps their words apart.
const BLOCKS = new Set([
    'paragraph',
    'heading',
    'blockquote',
    'code',
    'hr',
    'space',
    'br',
    'html',
]);

/** The words of a list of tokens, a space after each block. */
function words(tokens: Token[]): string {
    return tokens
        .map((token) => {
            const after = BLOCKS.has(token.type) ? ' ' : '';
            if (token.type === 'list') {
                const list = token as Tokens.List;
                return `${list.items.map((item) => words(item.tokens)).join(' ')} `;
            }
            if (token.type === 'table') {
                const table = token as Tokens.Table;
                const cells = [table.header, ...table.rows].flat();
                return `${cells.map((cell) => words(cell.tokens)).join(' ')} `;
            }
            if ('tokens' in token && token.tokens) {
                return words(token.tokens) + after;
            }
            if ('text' in token) return token.text + after;
            return ' ';
        })
        .join('');
}

/** User-written text without its Markdown, for a preview that shows it raw:
 *  marks dropped, a link or a cited item read as its label. */
export function plainText(content: string): string {
    return words(marked.lexer(content)).replace(/\s+/g, ' ').trim();
}
