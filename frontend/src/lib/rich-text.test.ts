import { describe, expect, it } from 'vitest';
import {
    citation,
    citationEdit,
    citationKind,
    citationPath,
    findTrigger,
    highlight,
    insertLink,
    matches,
    type TextEdit,
    type TextState,
    toggleList,
    toggleMark,
} from './rich-text';

/** Apply an edit, and mark the new selection with [ and ]. */
function apply(value: string, edit: TextEdit): string {
    const next = value.slice(0, edit.from) + edit.insert + value.slice(edit.to);
    return (
        next.slice(0, edit.selectStart) +
        '[' +
        next.slice(edit.selectStart, edit.selectEnd) +
        ']' +
        next.slice(edit.selectEnd)
    );
}

/** A state from a text where [ and ] mark the selection. */
function state(marked: string): TextState {
    const start = marked.indexOf('[');
    const end = marked.indexOf(']') - 1;
    return { value: marked.replace('[', '').replace(']', ''), start, end };
}

/** Run an edit on a marked text and return the marked result. */
function run(marked: string, edit: (s: TextState) => TextEdit): string {
    const s = state(marked);
    return apply(s.value, edit(s));
}

describe('toggleMark', () => {
    it('wraps the selection in bold', () => {
        expect(run('See you [Thursday]', (s) => toggleMark(s, '**'))).toBe(
            'See you **[Thursday]**',
        );
    });

    it('leaves the spaces around the selection outside', () => {
        expect(run('See [you ]now', (s) => toggleMark(s, '*'))).toBe(
            'See *[you]* now',
        );
    });

    it('takes the word under the caret', () => {
        expect(run('See you Thu[]rsday', (s) => toggleMark(s, '**'))).toBe(
            'See you **[Thursday]**',
        );
    });

    it('writes empty marks with the caret between them', () => {
        expect(run('See []', (s) => toggleMark(s, '**'))).toBe('See **[]**');
    });

    it('takes bold off', () => {
        expect(run('See **[you]**', (s) => toggleMark(s, '**'))).toBe(
            'See [you]',
        );
    });

    it('adds italic to bold words', () => {
        expect(run('See **[you]**', (s) => toggleMark(s, '*'))).toBe(
            'See ***[you]***',
        );
    });

    it('takes off the marks the selection holds', () => {
        expect(run('[**bold**] text', (s) => toggleMark(s, '**'))).toBe(
            '[bold] text',
        );
    });

    it('does not take bold for italic marks', () => {
        expect(run('[**bold**]', (s) => toggleMark(s, '*'))).toBe(
            '*[**bold**]*',
        );
    });

    it('takes italic off bold and italic words', () => {
        expect(run('See ***[you]***', (s) => toggleMark(s, '*'))).toBe(
            'See **[you]**',
        );
    });
});

describe('toggleList', () => {
    it('turns the selected lines into a list', () => {
        expect(run('[Lean on\nDanza]', toggleList)).toBe(
            '[- Lean on\n- Danza]',
        );
    });

    it('takes the whole line of the caret and keeps the caret', () => {
        expect(run('Intro\nLean[] on', toggleList)).toBe('Intro\n- Lean[] on');
    });

    it('turns a list back into lines', () => {
        expect(run('[- Lean on\n- Danza]', toggleList)).toBe(
            '[Lean on\nDanza]',
        );
    });

    it('leaves blank lines without a bullet', () => {
        expect(run('[a\n\nb]', toggleList)).toBe('[- a\n\n- b]');
    });

    it('puts the caret after the bullet of an empty line', () => {
        expect(run('Intro\n[]', toggleList)).toBe('Intro\n- []');
    });

    it('handles a caret before a leading line break', () => {
        expect(run('[]\nfoo', toggleList)).toBe('- []\nfoo');
    });

    it('does not take the line a selection ends at the start of', () => {
        expect(run('[a\n]b', toggleList)).toBe('[- a]\nb');
    });
});

describe('insertLink', () => {
    it('leaves the caret where the address goes', () => {
        expect(run('Read the [program]', insertLink)).toBe(
            'Read the [program]([])',
        );
    });

    it('turns a selected address into the target', () => {
        expect(run('Read [https://example.org]', insertLink)).toBe(
            'Read [[]](https://example.org)',
        );
    });

    it('writes an empty link with the caret on its text', () => {
        expect(run('Read []', insertLink)).toBe('Read [[]]()');
    });
});

describe('findTrigger', () => {
    it('finds the words typed after a #', () => {
        expect(findTrigger('We start with #sev', 18)).toEqual({
            start: 14,
            symbol: '#',
            query: 'sev',
        });
    });

    it('allows one space between words', () => {
        expect(findTrigger('#seven nation', 13)?.query).toBe('seven nation');
    });

    it('stops at two spaces', () => {
        expect(findTrigger('#seven  nation', 14)).toBeNull();
    });

    it('finds a bare #', () => {
        expect(findTrigger('Bring #', 7)).toEqual({
            start: 6,
            symbol: '#',
            query: '',
        });
    });

    it('finds the name typed after an @', () => {
        expect(findTrigger('Thanks @ann', 11)).toEqual({
            start: 7,
            symbol: '@',
            query: 'ann',
        });
    });

    it('ignores an email address', () => {
        expect(findTrigger('Write to ann@example.org', 24)).toBeNull();
    });

    it('ignores a heading', () => {
        expect(findTrigger('# Program', 9)).toBeNull();
    });

    it('ignores a # inside a word', () => {
        expect(findTrigger('Key of C#', 9)).toBeNull();
    });

    it('only reads the line of the caret', () => {
        expect(findTrigger('#seven\nnation', 13)).toBeNull();
    });

    it('gives up after 40 characters', () => {
        const long = `#${'a'.repeat(41)}`;
        expect(findTrigger(long, long.length)).toBeNull();
    });

    it('finds the name typed after a :', () => {
        expect(findTrigger('See you :tada', 13)).toEqual({
            start: 8,
            symbol: ':',
            query: 'tada',
        });
    });

    it('reads accented names after a :', () => {
        expect(findTrigger(':fête', 5)?.query).toBe('fête');
    });

    it('ends the name of an emoji at a space', () => {
        expect(findTrigger('See you :party time', 19)).toBeNull();
    });

    it('ignores a : followed by a space, as French writes it', () => {
        expect(findTrigger('Note : bring', 12)).toBeNull();
    });

    it('ignores a : inside a time or an address', () => {
        expect(findTrigger('At 18:30', 8)).toBeNull();
        expect(findTrigger('See https://example', 19)).toBeNull();
    });

    it('takes the : nearest the caret after a #', () => {
        expect(findTrigger('Room #1 :tada', 13)).toEqual({
            start: 8,
            symbol: ':',
            query: 'tada',
        });
    });

    it('keeps a : inside the words of a #', () => {
        expect(findTrigger('#Star:wars', 10)?.symbol).toBe('#');
    });
});

describe('matches', () => {
    it('ignores case and accents', () => {
        expect(matches('Fête de la musique', 'FETE')).toBe(true);
    });

    it('rejects a name without the words', () => {
        expect(matches('Street set', 'carnival')).toBe(false);
    });
});

describe('citations', () => {
    const id = '6e1f2a3b-0c4d-4e5f-8a9b-0c1d2e3f4a5b';

    it('builds the page of each kind of item', () => {
        expect(citationPath('piece', 'turbo', id)).toBe(
            `/fanfare/turbo/partitions/${id}`,
        );
        expect(citationPath('setlist', 'turbo', id)).toBe(
            `/fanfare/turbo/partitions/setlists/${id}`,
        );
        expect(citationPath('event', 'turbo', id)).toBe(
            `/fanfare/turbo/events/${id}`,
        );
    });

    it('reads the kind back from the page', () => {
        expect(citationKind(`/fanfare/turbo/partitions/${id}`)).toBe('piece');
        expect(citationKind(`/fanfare/turbo/partitions/setlists/${id}`)).toBe(
            'setlist',
        );
        expect(citationKind(`/fanfare/turbo/events/${id}`)).toBe('event');
    });

    it('reads a cited musician back from the page', () => {
        expect(citation(`/fanfare/turbo/settings/members/${id}`)).toEqual({
            band: 'turbo',
            kind: 'member',
            id,
        });
    });

    it('does not see a citation in other links', () => {
        expect(citationKind('https://example.org')).toBeNull();
        expect(citationKind(`/fanfare/turbo/events/${id}/edit`)).toBeNull();
        expect(citationKind('/fanfare/turbo/partitions/setlists')).toBeNull();
    });

    it('replaces the typed # with a link and a space', () => {
        const value = 'We start with #sev';
        const trigger = { start: 14, symbol: '#' as const, query: 'sev' };
        expect(
            apply(
                value,
                citationEdit(value, trigger, 18, 'Seven [live]', '/p/1'),
            ),
        ).toBe('We start with [Seven \\[live\\]](/p/1) []');
    });

    it('adds no space before punctuation', () => {
        const value = 'Play #sev.';
        const trigger = { start: 5, symbol: '#' as const, query: 'sev' };
        expect(
            apply(value, citationEdit(value, trigger, 9, 'Seven', '/p')),
        ).toBe('Play [Seven](/p)[].');
    });
});

describe('highlight', () => {
    /** The segments as "kind:text", plain text left bare. */
    const show = (text: string, trigger?: { start: number; end: number }) =>
        highlight(text, trigger).map((s) =>
            s.kind ? `${s.kind}:${s.text}` : s.text,
        );
    const id = '6e1f2a3b-0c4d-4e5f-8a9b-0c1d2e3f4a5b';

    it('greys the marks of bold and italic words', () => {
        expect(show('See **you** *now*')).toEqual([
            'See ',
            'mark:**',
            'you',
            'mark:**',
            ' ',
            'mark:*',
            'now',
            'mark:*',
        ]);
    });

    it('leaves a lone star alone', () => {
        expect(show('5 * 3 * 2')).toEqual(['5 * 3 * 2']);
    });

    it('greys the marks of a heading', () => {
        expect(show('## Program\n#seven')).toEqual([
            'mark:##',
            ' Program\n#seven',
        ]);
    });

    it('greys a bullet', () => {
        expect(show('- Lean on')).toEqual(['mark:-', ' Lean on']);
    });

    it('shows a citation as a pill and greys its address', () => {
        const path = `/fanfare/t/partitions/${id}`;
        expect(show(`Play [Lean on](${path})`)).toEqual([
            'Play ',
            'mark:[',
            'cite:Lean on',
            `address:](${path})`,
        ]);
    });

    it('underlines the label of another link', () => {
        expect(show('[site](https://e.org)')).toEqual([
            'mark:[',
            'link:site',
            'mark:](https://e.org)',
        ]);
    });

    it('marks the "#" being typed', () => {
        expect(show('Play #sev', { start: 5, end: 9 })).toEqual([
            'Play ',
            'trigger:#sev',
        ]);
    });
});
