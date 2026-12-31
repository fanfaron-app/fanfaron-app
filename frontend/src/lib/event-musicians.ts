import { attendanceLabel } from '#lib/attendance.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { DIETS, type Diet } from '#lib/logistics.ts';
import * as m from '#lib/paraglide/messages.js';
import type { PlayabilityStatus } from '#lib/playability.ts';

/** A musician's answer to an event, as the event detail serves it. */
export interface AttendanceItem {
    musician_id: string;
    musician_name: string;
    avatar: string | null;
    email: string | null;
    phone: string | null;
    /** The instrument played at this event: the one chosen for it, else the
     *  musician's main one. */
    instrument_id: string | null;
    instrument_kind: string | null;
    status: string;
    comment: string | null;
    has_left: boolean;
    off_roster?: boolean;
    /** Null unless this reader runs the event, or the musician never said. */
    diet: string | null;
}

export interface PupitrePlayability {
    instrument_kind: string;
    present_count: number;
    maybe_count: number;
    minimum_required: number;
    status: PlayabilityStatus;
}

export interface Playability {
    status: PlayabilityStatus;
    pupitres: PupitrePlayability[];
}

/** An instrument of the band. */
export interface BandInstrument {
    id: string;
    kind: string;
}

/** A section in the board's summary. */
export interface SectionCount {
    /** Key of the section in the musician list. */
    anchor: string;
    kind: string | null;
    name: string;
    present: number;
    maybe: number;
    /** How many the band needs, when it set a minimum. */
    minimum: number | null;
    status: PlayabilityStatus | null;
    /** Whether the section needs nobody more. Never so in a band that sets no
     *  minimum: nothing tells. */
    complete: boolean;
}

/** The musicians of one section, with the counts the board reads. */
export interface InstrumentGroup {
    instrumentId: string | null;
    instrumentKind: string | null;
    instrumentName: string;
    attendances: AttendanceItem[];
    presentCount: number;
    maybeCount: number;
    minimumRequired: number | null;
    status: PlayabilityStatus | null;
}

/** A section's key in the summary and the musician list. */
export function sectionKey(instrumentId: string | null): string {
    return instrumentId ?? 'none';
}

/** The musicians by section, in the band's order of instruments. A section
 *  with nobody shows only when the band needs someone there. Those with no
 *  instrument come last. */
export function sectionGroups(
    attendances: AttendanceItem[],
    instruments: BandInstrument[],
    playability: Playability | null,
): InstrumentGroup[] {
    const byInstrument = new Map<string | null, AttendanceItem[]>();
    for (const att of attendances) {
        const list = byInstrument.get(att.instrument_id) ?? [];
        list.push(att);
        byInstrument.set(att.instrument_id, list);
    }
    const playabilityByKind = new Map(
        (playability?.pupitres ?? []).map((p) => [p.instrument_kind, p]),
    );

    const groups: InstrumentGroup[] = [];
    for (const inst of instruments) {
        const atts = byInstrument.get(inst.id) ?? [];
        const pData = playabilityByKind.get(inst.kind);
        if (atts.length === 0 && (!pData || pData.minimum_required === 0)) {
            continue;
        }
        groups.push({
            instrumentId: inst.id,
            instrumentKind: inst.kind,
            instrumentName: instrumentKindLabel(inst.kind),
            attendances: atts,
            presentCount: pData?.present_count ?? count(atts, 'PRESENT'),
            maybeCount: pData?.maybe_count ?? count(atts, 'MAYBE'),
            minimumRequired: pData?.minimum_required ?? null,
            status: pData?.status ?? null,
        });
    }

    const noInstrument = byInstrument.get(null) ?? [];
    if (noInstrument.length > 0) {
        groups.push({
            instrumentId: null,
            instrumentKind: null,
            instrumentName: m.common_noInstrument(),
            attendances: noInstrument,
            presentCount: count(noInstrument, 'PRESENT'),
            maybeCount: count(noInstrument, 'MAYBE'),
            minimumRequired: null,
            status: null,
        });
    }
    return groups;
}

/** How many answered `status`. */
function count(attendances: AttendanceItem[], status: string): number {
    return attendances.filter((a) => a.status === status).length;
}

/** The sections the board's summary shows.
 *
 * In a band that sets minimums, an optional section is complete when somebody
 * is present, and left out when nobody answered yes or maybe: it says nothing
 * worth the room.
 * Musicians with no instrument are never complete: the band has something to
 * fix there.
 *
 * A band that sets none leaves no way to tell, and sees every section: an
 * empty one is then the very thing to see. The API only lists sections that
 * have a minimum. */
export function summarySections(
    groups: InstrumentGroup[],
    playability: Playability | null,
): SectionCount[] {
    const countsHeads = (playability?.pupitres.length ?? 0) > 0;
    return groups
        .filter(
            (group) =>
                !countsHeads ||
                group.minimumRequired != null ||
                group.presentCount + group.maybeCount > 0,
        )
        .map((group) => ({
            anchor: sectionKey(group.instrumentId),
            kind: group.instrumentKind,
            name: group.instrumentName,
            present: group.presentCount,
            maybe: group.maybeCount,
            minimum: group.minimumRequired,
            status: group.status,
            complete:
                countsHeads &&
                (group.status === 'playable' ||
                    (group.status === null &&
                        group.instrumentId !== null &&
                        group.presentCount > 0)),
        }));
}

/** How many gave each answer. A member who left since still counts: they
 *  answered, and the list shows them. */
export function answerTotals(attendances: AttendanceItem[]): {
    present: number;
    maybe: number;
    absent: number;
    none: number;
} {
    const present = count(attendances, 'PRESENT');
    const maybe = count(attendances, 'MAYBE');
    const absent = count(attendances, 'ABSENT');
    return {
        present,
        maybe,
        absent,
        none: attendances.length - present - maybe - absent,
    };
}

/** The order the answers are listed in, the missing one last. */
const ANSWER_ORDER = ['PRESENT', 'MAYBE', 'ABSENT', 'NOT_ANSWERED'] as const;

/** The musicians by answer, in the order of the answer buttons, those with
 *  no answer last. An answer nobody gave is left out. */
export function answerGroups(
    attendances: AttendanceItem[],
): { status: string; label: string; attendances: AttendanceItem[] }[] {
    return ANSWER_ORDER.map((status) => ({
        status,
        label: attendanceLabel(status),
        attendances: attendances.filter((a) =>
            status === 'NOT_ANSWERED'
                ? !ANSWER_ORDER.slice(0, 3).includes(a.status as never)
                : a.status === status,
        ),
    })).filter((group) => group.attendances.length > 0);
}

/** The musicians who eat at the event, by diet: those who come or may come.
 *  The diets in the order of the meal counts, "not specified" last. */
export function dietGroups(
    attendances: AttendanceItem[],
): { diet: Diet | null; attendances: AttendanceItem[] }[] {
    const eating = attendances.filter(
        (a) => a.status === 'PRESENT' || a.status === 'MAYBE',
    );
    const known = (a: AttendanceItem): Diet | null =>
        a.diet && DIETS.includes(a.diet as Diet) ? (a.diet as Diet) : null;
    return [...DIETS, null]
        .map((diet) => ({
            diet,
            attendances: eating.filter((a) => known(a) === diet),
        }))
        .filter((group) => group.attendances.length > 0);
}
