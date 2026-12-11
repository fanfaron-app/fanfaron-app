import { describe, expect, it } from 'vitest';
import { compareVoices, type Part, partVoice } from './attachments';

function part(label: string | null): Part {
    return {
        id: label ?? 'none',
        filename: '',
        thumbnail_url: null,
        original_name: '',
        content_type: 'application/pdf',
        label,
        instrument_ids: ['trumpet'],
    };
}

describe('partVoice', () => {
    it('reads the first number of the label', () => {
        expect(partVoice('2')).toBe(2);
        expect(partVoice('1 percus')).toBe(1);
        expect(partVoice('Trompette 10')).toBe(10);
    });

    it('skips a year', () => {
        expect(partVoice('Version 2019 – Trompette 1')).toBe(1);
    });

    it('is null when the label has no number', () => {
        expect(partVoice(null)).toBeNull();
        expect(partVoice('solo')).toBeNull();
        expect(partVoice('clé de sol')).toBeNull();
    });
});

describe('compareVoices', () => {
    it('sorts voices by number, not as text', () => {
        const labels = ['10', '2', '1', '3'].map(part).sort(compareVoices);
        expect(labels.map((p) => p.label)).toEqual(['1', '2', '3', '10']);
    });

    it('puts a part without a number first', () => {
        const labels = ['2', 'solo', '1', null].map(part).sort(compareVoices);
        expect(labels.map((p) => p.label)).toEqual([null, 'solo', '1', '2']);
    });
});
