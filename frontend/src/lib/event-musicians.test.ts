import { describe, expect, it } from 'vitest';
import {
    type AttendanceItem,
    answerGroups,
    answerTotals,
    dietGroups,
    sectionGroups,
    summarySections,
} from './event-musicians';

/** An answer, with what the tests do not care about filled in. */
function att(
    name: string,
    status: string,
    extra: Partial<AttendanceItem> = {},
): AttendanceItem {
    return {
        musician_id: name,
        musician_name: name,
        avatar: null,
        email: null,
        phone: null,
        instrument_id: 'trumpet',
        instrument_kind: 'TRUMPET',
        status,
        comment: null,
        has_left: false,
        diet: null,
        ...extra,
    };
}

const INSTRUMENTS = [
    { id: 'trumpet', kind: 'TRUMPET' },
    { id: 'tuba', kind: 'TUBA' },
    { id: 'drums', kind: 'DRUMS' },
];

describe('sectionGroups', () => {
    it('groups the musicians by the instrument they play at the event', () => {
        const groups = sectionGroups(
            [
                att('Ann', 'PRESENT'),
                att('Bob', 'MAYBE', {
                    instrument_id: 'drums',
                    instrument_kind: 'DRUMS',
                }),
            ],
            INSTRUMENTS,
            null,
        );
        expect(
            groups.map((g) => [g.instrumentKind, g.attendances.length]),
        ).toEqual([
            ['TRUMPET', 1],
            ['DRUMS', 1],
        ]);
        expect(groups[0].presentCount).toBe(1);
        expect(groups[1].maybeCount).toBe(1);
    });

    it('keeps an empty section the band needs, with the server counts', () => {
        const groups = sectionGroups([att('Ann', 'PRESENT')], INSTRUMENTS, {
            status: 'not_playable',
            pupitres: [
                {
                    instrument_kind: 'TUBA',
                    present_count: 0,
                    maybe_count: 0,
                    minimum_required: 1,
                    status: 'not_playable',
                },
            ],
        });
        const tuba = groups.find((g) => g.instrumentKind === 'TUBA');
        expect(tuba?.attendances).toEqual([]);
        expect(tuba?.minimumRequired).toBe(1);
        expect(tuba?.status).toBe('not_playable');
    });

    it('puts the musicians with no instrument last', () => {
        const groups = sectionGroups(
            [
                att('Ann', 'PRESENT', {
                    instrument_id: null,
                    instrument_kind: null,
                }),
                att('Bob', 'PRESENT'),
            ],
            INSTRUMENTS,
            null,
        );
        expect(groups.at(-1)?.instrumentId).toBeNull();
        expect(groups.at(-1)?.presentCount).toBe(1);
    });
});

describe('summarySections', () => {
    it('leaves out an optional empty section when the band counts heads', () => {
        const playability = {
            status: 'playable' as const,
            pupitres: [
                {
                    instrument_kind: 'TRUMPET',
                    present_count: 1,
                    maybe_count: 0,
                    minimum_required: 1,
                    status: 'playable' as const,
                },
            ],
        };
        const groups = sectionGroups(
            [
                att('Ann', 'PRESENT'),
                att('Bob', 'ABSENT', {
                    instrument_id: 'drums',
                    instrument_kind: 'DRUMS',
                }),
            ],
            INSTRUMENTS,
            playability,
        );
        expect(summarySections(groups, playability).map((s) => s.kind)).toEqual(
            ['TRUMPET'],
        );
    });

    it('keeps every section when the band sets no minimum', () => {
        const groups = sectionGroups(
            [
                att('Bob', 'ABSENT', {
                    instrument_id: 'drums',
                    instrument_kind: 'DRUMS',
                }),
            ],
            INSTRUMENTS,
            null,
        );
        expect(summarySections(groups, null).map((s) => s.anchor)).toEqual([
            'drums',
        ]);
    });
});

describe('answerTotals', () => {
    it('counts each answer, a member who left since included', () => {
        expect(
            answerTotals([
                att('Ann', 'PRESENT'),
                att('Bob', 'MAYBE'),
                att('Cid', 'ABSENT'),
                att('Dan', 'NOT_ANSWERED'),
                att('Eve', 'PRESENT', { has_left: true }),
            ]),
        ).toEqual({ present: 2, maybe: 1, absent: 1, none: 1 });
    });
});

describe('answerGroups', () => {
    it('lists the answers in button order, the missing ones last', () => {
        const groups = answerGroups([
            att('Dan', 'NOT_ANSWERED'),
            att('Cid', 'ABSENT'),
            att('Ann', 'PRESENT'),
        ]);
        expect(groups.map((g) => g.status)).toEqual([
            'PRESENT',
            'ABSENT',
            'NOT_ANSWERED',
        ]);
    });
});

describe('dietGroups', () => {
    it('lists who comes or may come by diet, the unknown ones last', () => {
        const groups = dietGroups([
            att('Ann', 'PRESENT', { diet: 'VEGAN' }),
            att('Bob', 'MAYBE'),
            att('Cid', 'ABSENT', { diet: 'VEGAN' }),
            att('Dan', 'NOT_ANSWERED', { diet: 'OMNIVORE' }),
            att('Eve', 'PRESENT', { diet: 'OMNIVORE' }),
        ]);
        expect(
            groups.map((g) => [
                g.diet,
                g.attendances.map((a) => a.musician_name),
            ]),
        ).toEqual([
            ['OMNIVORE', ['Eve']],
            ['VEGAN', ['Ann']],
            [null, ['Bob']],
        ]);
    });
});
