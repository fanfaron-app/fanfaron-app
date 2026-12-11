import { describe, expect, it } from 'vitest';
import {
    type RosterMember,
    summarizeGarments,
    tallyDiets,
} from '#lib/logistics.ts';

function member(overrides: Partial<RosterMember> = {}): RosterMember {
    return {
        role: 'MEMBER',
        is_pending: false,
        has_left: false,
        garment_cut: 'UNISEX',
        garment_size: 'M',
        ...overrides,
    };
}

describe('summarizeGarments', () => {
    it('counts the band by role', () => {
        const summary = summarizeGarments([
            member(),
            member({ role: 'BOARD' }),
            member({ role: 'GUEST' }),
        ]);
        expect(summary.headcount).toEqual({ active: 2, guests: 1, total: 3 });
    });

    it('leaves out invitations nobody accepted and members who left', () => {
        const summary = summarizeGarments([
            member(),
            member({ is_pending: true }),
            member({ has_left: true }),
        ]);
        expect(summary.headcount.total).toBe(1);
        expect(summary.groups[0].rows[0].total).toBe(1);
    });

    it('groups by cut then size, in the order the order form reads', () => {
        const summary = summarizeGarments([
            member({ garment_cut: 'FITTED', garment_size: 'XXL' }),
            member({ garment_cut: 'UNISEX', garment_size: 'L' }),
            member({ garment_cut: 'UNISEX', garment_size: 'XS' }),
            member({ garment_cut: 'UNISEX', garment_size: 'L', role: 'GUEST' }),
        ]);

        expect(summary.groups.map((g) => g.cut)).toEqual(['UNISEX', 'FITTED']);
        const unisex = summary.groups[0];
        expect(unisex.rows.map((r) => r.size)).toEqual(['XS', 'L']);
        expect(unisex.rows[1]).toEqual({
            size: 'L',
            active: 1,
            guests: 1,
            total: 2,
        });
        expect(unisex).toMatchObject({ active: 2, guests: 1, total: 3 });
    });

    it('counts half an answer as no answer', () => {
        // You cannot order a shirt with a size and no cut, so the member is
        // undecided rather than silently filed under one of the two cuts.
        const summary = summarizeGarments([
            member({ garment_cut: null }),
            member({ garment_size: null }),
            member({ garment_cut: null, garment_size: null, role: 'GUEST' }),
        ]);
        expect(summary.groups).toEqual([]);
        expect(summary.unspecified).toEqual({ active: 2, guests: 1, total: 3 });
    });

    it('treats a value it does not know as no answer', () => {
        // The enum could gain a value the cached bundle has never heard of.
        // Counting it under a size that does not exist would order it.
        const summary = summarizeGarments([member({ garment_size: 'XXXXL' })]);
        expect(summary.groups).toEqual([]);
        expect(summary.unspecified.total).toBe(1);
    });

    it('answers an empty band without inventing rows', () => {
        expect(summarizeGarments([])).toEqual({
            headcount: { active: 0, guests: 0, total: 0 },
            groups: [],
            unspecified: { active: 0, guests: 0, total: 0 },
        });
    });
});

describe('tallyDiets', () => {
    const answer = (status: string, diet: string | null) => ({ status, diet });

    it('counts yes and maybe apart, and nobody else', () => {
        const rows = tallyDiets([
            answer('PRESENT', 'VEGAN'),
            answer('MAYBE', 'VEGAN'),
            answer('ABSENT', 'VEGAN'),
            answer('NOT_ANSWERED', 'VEGAN'),
        ]);
        expect(rows).toEqual([{ diet: 'VEGAN', present: 1, maybe: 1 }]);
    });

    it('reads in the declared order, with the unanswered ones last', () => {
        const rows = tallyDiets([
            answer('PRESENT', null),
            answer('PRESENT', 'VEGAN'),
            answer('PRESENT', 'OMNIVORE'),
            answer('PRESENT', 'VEGETARIAN'),
        ]);
        expect(rows.map((r) => r.diet)).toEqual([
            'OMNIVORE',
            'VEGETARIAN',
            'VEGAN',
            null,
        ]);
    });

    it('files a diet it does not know under "not specified"', () => {
        const rows = tallyDiets([answer('PRESENT', 'PESCATARIAN')]);
        expect(rows).toEqual([{ diet: null, present: 1, maybe: 0 }]);
    });

    it('says nothing when nobody has answered', () => {
        expect(tallyDiets([answer('NOT_ANSWERED', null)])).toEqual([]);
    });
});
