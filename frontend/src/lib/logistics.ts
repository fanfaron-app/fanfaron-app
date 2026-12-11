import {
    CircleQuestionMark,
    Drumstick,
    type LucideIcon,
    Salad,
    Vegan,
} from '@lucide/svelte';
import * as m from '#lib/paraglide/messages.js';

// What the band needs to clothe and feed a member — a t-shirt, a sweatshirt,
// whatever it orders next. Mirrors the backend enums
// (fanfaron.models.base.GarmentCut, GarmentSize and Diet); the orders below are
// the ones every screen reads them in, which is why they are arrays and not
// sets — an order form sorted alphabetically is unreadable.
export const GARMENT_CUTS = ['UNISEX', 'FITTED'] as const;
export const GARMENT_SIZES = [
    'XS',
    'S',
    'M',
    'L',
    'XL',
    'XXL',
    'XXXL',
] as const;
export const DIETS = ['OMNIVORE', 'VEGETARIAN', 'VEGAN'] as const;

export type GarmentCut = (typeof GARMENT_CUTS)[number];
export type GarmentSize = (typeof GARMENT_SIZES)[number];
export type Diet = (typeof DIETS)[number];

const CUT_LABELS: Record<GarmentCut, () => string> = {
    UNISEX: m.logistics_cutUnisex,
    FITTED: m.logistics_cutFitted,
};

const DIET_LABELS: Record<Diet, () => string> = {
    OMNIVORE: m.logistics_dietOmnivore,
    VEGETARIAN: m.logistics_dietVegetarian,
    VEGAN: m.logistics_dietVegan,
};

/** The icon beside each diet. None reads alone: a label always goes with it. */
export const DIET_ICONS: Record<Diet, LucideIcon> = {
    OMNIVORE: Drumstick,
    VEGETARIAN: Salad,
    VEGAN: Vegan,
};

/** The icon of a diet, or a question mark for a diet not given. */
export function dietIcon(value: string | null | undefined): LucideIcon {
    return (value && DIET_ICONS[value as Diet]) || CircleQuestionMark;
}

/** Localized label for a garment cut, or the "not specified" wording. */
export function garmentCutLabel(value: string | null | undefined): string {
    if (!value) return m.logistics_notSpecified();
    return CUT_LABELS[value as GarmentCut]?.() ?? value;
}

/** Localized label for a diet, or the "not specified" wording. */
export function dietLabel(value: string | null | undefined): string {
    if (!value) return m.logistics_notSpecified();
    return DIET_LABELS[value as Diet]?.() ?? value;
}

/** A garment, as it goes onto the order form: a cut and a size, both or
 *  neither. Somebody who gave only one of the two is counted as undecided —
 *  you cannot order half of one. */
export function garmentLabel(
    cut: string | null | undefined,
    size: string | null | undefined,
): string {
    if (!cut || !size) return m.logistics_notSpecified();
    return `${garmentCutLabel(cut)} · ${size}`;
}

// --- Roster summary ---

/** The fields of a musician row this module reads. */
export interface RosterMember {
    role: string;
    is_pending: boolean;
    has_left: boolean;
    garment_cut: string | null;
    garment_size: string | null;
}

export interface Headcount {
    active: number;
    guests: number;
    total: number;
}

export interface GarmentRow extends Headcount {
    size: GarmentSize;
}

export interface GarmentGroup extends Headcount {
    cut: GarmentCut;
    rows: GarmentRow[];
}

export interface GarmentSummary {
    headcount: Headcount;
    groups: GarmentGroup[];
    /** Members counted in no size, because they gave no answer or half of one.
     *  Shown rather than dropped: without it the board orders too few. */
    unspecified: Headcount;
}

function empty(): Headcount {
    return { active: 0, guests: 0, total: 0 };
}

function add(count: Headcount, isGuest: boolean): void {
    if (isGuest) count.guests += 1;
    else count.active += 1;
    count.total += 1;
}

/** Count the band's garments, by cut then by size.
 *
 *  Pending invitations and members who left are left out entirely: the board is
 *  ordering for the people who are in the band now, and the server sends
 *  nothing about the others anyway.
 */
export function summarizeGarments(members: RosterMember[]): GarmentSummary {
    const headcount = empty();
    const unspecified = empty();
    const byCut = new Map<GarmentCut, Map<GarmentSize, Headcount>>();

    for (const member of members) {
        if (member.is_pending || member.has_left) continue;
        const isGuest = member.role === 'GUEST';
        add(headcount, isGuest);

        const cut = member.garment_cut as GarmentCut | null;
        const size = member.garment_size as GarmentSize | null;
        if (
            !cut ||
            !size ||
            !GARMENT_CUTS.includes(cut) ||
            !GARMENT_SIZES.includes(size)
        ) {
            add(unspecified, isGuest);
            continue;
        }

        let sizes = byCut.get(cut);
        if (!sizes) {
            sizes = new Map();
            byCut.set(cut, sizes);
        }
        let count = sizes.get(size);
        if (!count) {
            count = empty();
            sizes.set(size, count);
        }
        add(count, isGuest);
    }

    const groups: GarmentGroup[] = [];
    for (const cut of GARMENT_CUTS) {
        const sizes = byCut.get(cut);
        if (!sizes) continue;
        const group: GarmentGroup = { cut, rows: [], ...empty() };
        for (const size of GARMENT_SIZES) {
            const count = sizes.get(size);
            if (!count) continue;
            group.rows.push({ size, ...count });
            group.active += count.active;
            group.guests += count.guests;
            group.total += count.total;
        }
        groups.push(group);
    }

    return { headcount, groups, unspecified };
}

// --- Meal counts on one event ---

/** The fields of an attendance row this module reads. */
export interface DietAttendance {
    status: string;
    diet: string | null;
}

export interface DietTally {
    diet: Diet | null;
    /** Answered yes. */
    present: number;
    /** Answered maybe: a meal that may or may not be eaten, kept apart rather
     *  than folded in, exactly like the desk counters above it. */
    maybe: number;
}

/** Count the meals an event has to provide, in the declared diet order with the
 *  unanswered ones last. Only the musicians who said yes or maybe are counted:
 *  an absent member does not eat, and a silent one is not a head the organizer
 *  can announce. Rows nobody falls into are left out. */
export function tallyDiets(attendances: DietAttendance[]): DietTally[] {
    const tallies = new Map<Diet | null, DietTally>();
    for (const attendance of attendances) {
        if (attendance.status !== 'PRESENT' && attendance.status !== 'MAYBE') {
            continue;
        }
        const raw = attendance.diet as Diet | null;
        const diet = raw && DIETS.includes(raw) ? raw : null;
        let tally = tallies.get(diet);
        if (!tally) {
            tally = { diet, present: 0, maybe: 0 };
            tallies.set(diet, tally);
        }
        if (attendance.status === 'PRESENT') tally.present += 1;
        else tally.maybe += 1;
    }

    const ordered: DietTally[] = [];
    for (const diet of DIETS) {
        const tally = tallies.get(diet);
        if (tally) ordered.push(tally);
    }
    const unknown = tallies.get(null);
    if (unknown) ordered.push(unknown);
    return ordered;
}
