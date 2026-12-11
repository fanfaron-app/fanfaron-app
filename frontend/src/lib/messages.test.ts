import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { baseLocale, locales } from './paraglide/runtime.js';

// Paraglide shows the English text for a message a language lacks, and
// prints a placeholder it does not know as is. Nothing else would notice.

type Variants = {
    declarations: string[];
    selectors: string[];
    match: Record<string, string>;
};
type Message = string | Variants[];

/** The messages of a language, read from its file. */
function read(locale: string): Record<string, Message> {
    const path = join(import.meta.dirname, `../../messages/${locale}.json`);
    const messages = JSON.parse(readFileSync(path, 'utf-8'));
    delete messages.$schema;
    return messages;
}

/** Each text of a message by case: the message itself, or its variants. */
function texts(message: Message): [string, string][] {
    return typeof message === 'string'
        ? [['', message]]
        : message.flatMap((variants, index) =>
              Object.entries(variants.match).map(
                  ([when, text]): [string, string] => [
                      `${index} ${when}`,
                      text,
                  ],
              ),
          );
}

/** The placeholders and link targets of a text, each once, sorted. A
 *  language may use one more often than English: the standard German and
 *  Dutch SEPA mandates name the creditor twice. */
function slots(text: string): string[] {
    const placeholders = text.match(/\{[^}]+\}/g) ?? [];
    const links = text.match(/href='[^']*'/g) ?? [];
    return [...new Set([...placeholders, ...links])].sort();
}

/** What a message is made of, whatever its words: its variants. */
function shape(message: Message): unknown {
    return typeof message === 'string'
        ? 'text'
        : message.map((variants) => ({
              declarations: variants.declarations,
              selectors: variants.selectors,
              cases: Object.keys(variants.match).sort(),
          }));
}

const base = read(baseLocale);

describe.each(locales.filter((locale) => locale !== baseLocale))(
    'messages in %s',
    (locale) => {
        const messages = read(locale);

        it('has every message, and no other', () => {
            expect(Object.keys(messages).sort()).toEqual(
                Object.keys(base).sort(),
            );
        });

        // A language may need variants where English needs none: « 1 activée,
        // 2 activées » for "{count} enabled".
        it('keeps the variants of each message', () => {
            for (const [key, message] of Object.entries(messages)) {
                if (typeof base[key] === 'string') continue;
                expect(shape(message), key).toEqual(shape(base[key]));
            }
        });

        it('keeps the placeholders and links of each text', () => {
            for (const [key, message] of Object.entries(messages)) {
                const expected = new Map(texts(base[key]));
                const only = typeof base[key] === 'string' ? base[key] : '';
                for (const [when, text] of texts(message)) {
                    expect(slots(text), `${key} ${when}`).toEqual(
                        slots(expected.get(when) ?? only),
                    );
                }
            }
        });
    },
);
