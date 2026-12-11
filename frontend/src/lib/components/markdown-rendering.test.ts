import { describe, expect, it } from 'vitest';
import { plainText, renderUserText } from '#lib/markdown.ts';

/**
 * What Markdown.svelte feeds to DOMPurify. The sanitiser needs a DOM and the
 * suite has none, so this covers the half that actually changes between marked
 * releases — its HTML output — with the options the component passes.
 */
const render = (source: string, region = 'FR') =>
    renderUserText(source, region).trim();

describe('announcement markdown', () => {
    it('renders the marks an announcement actually uses', () => {
        expect(render('**Rendez-vous** à 14h')).toBe(
            '<p><strong>Rendez-vous</strong> à 14h</p>',
        );
        expect(render('*place du marché*')).toBe(
            '<p><em>place du marché</em></p>',
        );
        expect(render('[le plan](https://example.org/plan)')).toBe(
            '<p><a target="_blank" rel="noopener noreferrer" href="https://example.org/plan">le plan</a></p>',
        );
    });

    it('renders a bullet list', () => {
        expect(render('- souba\n- trompette')).toBe(
            '<ul>\n<li>souba</li>\n<li>trompette</li>\n</ul>',
        );
    });

    it('keeps a line break typed on its own', () => {
        // People write notes line by line; without `breaks` the two lines ran
        // together into one.
        expect(render('Rendez-vous à 14h\nDevant la mairie')).toBe(
            '<p>Rendez-vous à 14h<br>Devant la mairie</p>',
        );
    });

    it('leaves raw html to the sanitiser rather than escaping it', () => {
        // marked passes it through; DOMPurify is what removes it in the
        // component. Asserting the split keeps the two responsibilities clear.
        expect(render('<script>alert(1)</script>')).toContain('<script>');
    });

    it('separates paragraphs on a tab-only line', () => {
        // Changed in marked 18: a line of tabs now breaks a paragraph the way a
        // line of spaces already did. Realistic trigger is text pasted from a
        // spreadsheet.
        expect(render('un\n\t\ndeux')).toBe('<p>un</p>\n<p>deux</p>');
    });

    it('renders an empty bullet as a list', () => {
        // Also new in 18 — previously a lone "- " produced a paragraph.
        expect(render('- ')).toBe('<ul>\n<li></li>\n</ul>');
    });
});

describe('links in user text', () => {
    it('links a bare URL', () => {
        expect(render('Voir https://example.org/plan pour le plan')).toBe(
            '<p>Voir <a target="_blank" rel="noopener noreferrer" href="https://example.org/plan">https://example.org/plan</a> pour le plan</p>',
        );
    });

    it('links a hostname written without its scheme', () => {
        expect(render('www.example.org')).toBe(
            '<p><a target="_blank" rel="noopener noreferrer" href="http://www.example.org">www.example.org</a></p>',
        );
    });

    it('links an email address', () => {
        // mailto: opens a client rather than a page, so no new tab.
        expect(render('Écris à marie@example.org')).toBe(
            '<p>Écris à <a href="mailto:marie@example.org">marie@example.org</a></p>',
        );
    });
});

describe('phone numbers in user text', () => {
    it('links a number written in the national convention', () => {
        expect(render('Contact sur place : 06 39 98 12 34')).toBe(
            '<p>Contact sur place : <a href="tel:+33639981234">06 39 98 12 34</a></p>',
        );
    });

    it('links a number carrying its international prefix', () => {
        expect(render('+33 6 39 98 12 34')).toBe(
            '<p><a href="tel:+33639981234">+33 6 39 98 12 34</a></p>',
        );
    });

    it('links each number of a pair', () => {
        expect(render('06 39 98 12 34 ou 01 99 00 12 34')).toBe(
            '<p><a href="tel:+33639981234">06 39 98 12 34</a> ou ' +
                '<a href="tel:+33199001234">01 99 00 12 34</a></p>',
        );
    });

    it('reads a national number against the region it is given', () => {
        // Nine digits: a Belgian number under BE, and nothing at all under FR,
        // where every number has ten.
        expect(render('09 123 45 67', 'BE')).toContain(
            'href="tel:+3291234567"',
        );
        expect(render('09 123 45 67', 'FR')).not.toContain('tel:');
    });

    it('leaves alone the digits that only look like a number', () => {
        // Dates, amounts, postcodes and IBANs share the shape without the
        // length or the prefix, and libphonenumber is what tells them apart.
        for (const text of [
            'Rendez-vous le 15 06 2027 à 20h30',
            'Facture de 1 234,56 € payée le 12 05',
            'IBAN FR76 3000 6000 0112 3456 7890 189',
            'Code postal 33130 Bègles, salle 12',
        ]) {
            expect(render(text)).not.toContain('tel:');
        }
    });

    it('does not touch digits that belong to a URL', () => {
        // The URL tokenizer takes the whole address first, so the trailing
        // digits are never offered to the phone tokenizer.
        expect(render('https://example.org/0639981234')).not.toContain('tel:');
    });

    it('does not nest a link inside a link label', () => {
        expect(render('[06 39 98 12 34](tel:+33639981234)')).toBe(
            '<p><a href="tel:+33639981234">06 39 98 12 34</a></p>',
        );
    });
});

describe('citations in user text', () => {
    const id = '6e1f2a3b-0c4d-4e5f-8a9b-0c1d2e3f4a5b';

    it('marks a cited piece so it shows as a pill', () => {
        expect(
            render(`On ouvre avec [Lean on](/fanfare/turbo/partitions/${id})`),
        ).toBe(
            `<p>On ouvre avec <a data-cite="piece" href="/fanfare/turbo/partitions/${id}">Lean on</a></p>`,
        );
    });

    it('keeps the escaped marks of a title as text', () => {
        expect(
            render(
                `[Seven \\[live\\]](/fanfare/turbo/partitions/setlists/${id})`,
            ),
        ).toBe(
            `<p><a data-cite="setlist" href="/fanfare/turbo/partitions/setlists/${id}">Seven [live]</a></p>`,
        );
    });

    it('marks a cited musician', () => {
        expect(
            render(`Merci [Ann](/fanfare/turbo/settings/members/${id})`),
        ).toBe(
            `<p>Merci <a data-cite="member" href="/fanfare/turbo/settings/members/${id}">Ann</a></p>`,
        );
    });

    it('leaves another page of the app a plain link', () => {
        expect(render(`[Modifier](/fanfare/turbo/events/${id}/edit)`)).toBe(
            `<p><a href="/fanfare/turbo/events/${id}/edit">Modifier</a></p>`,
        );
    });
});

describe('plain text of user text', () => {
    it('drops the marks and keeps the labels', () => {
        expect(
            plainText(
                '- **Thursday** with [Seven \\[live\\]](/fanfare/t/partitions/1)\n- [w](https://en.wikipedia.org/wiki/Foo_(bar))',
            ),
        ).toBe('Thursday with Seven [live] w');
    });

    it('adds no space around inline marks', () => {
        expect(
            plainText('**Thursday**: see [Lean on](/x), then foo**bar**baz'),
        ).toBe('Thursday: see Lean on, then foobarbaz');
    });

    it('keeps the words of a table', () => {
        expect(plainText('| a | b |\n| - | - |\n| c | d |')).toBe('a b c d');
    });

    it('keeps the paragraphs apart', () => {
        expect(plainText('One.\n\nTwo.')).toBe('One. Two.');
    });
});
