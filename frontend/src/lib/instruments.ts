import * as m from '#lib/paraglide/messages.js';
import { locales } from '#lib/paraglide/runtime.js';

// Fixed, non-customizable instrument catalog. Kept in sync with the backend
// InstrumentKind enum (fanfaron.models.base.InstrumentKind). The board selects a
// fanfare's instruments from this list.
export const INSTRUMENT_KINDS = [
    'CLARINET',
    'FLUTE',
    'SAX_SOPRANO',
    'SAX_ALTO',
    'SAX_TENOR',
    'SAX_BARITONE',
    'TRUMPET',
    'TROMBONE',
    'EUPHONIUM',
    'TUBA',
    'SOUSAPHONE',
    'BANJO',
    'DRUMS',
    'BASS_DRUM',
    'SNARE_DRUM',
    'PERCUSSION',
] as const;

// Not played, so never on a line-up: a band keeps sheet music for them only,
// such as the conductor's full score.
export const SCORE_ONLY_KINDS = ['CONDUCTOR'] as const;

// Every kind a part can be written for.
export const ALL_INSTRUMENT_KINDS = [
    ...INSTRUMENT_KINDS,
    ...SCORE_ONLY_KINDS,
] as const;

export type InstrumentKind = (typeof ALL_INSTRUMENT_KINDS)[number];

// Preselected when creating a band. The server creates exactly what is sent.
export const DEFAULT_INSTRUMENT_KINDS: InstrumentKind[] = [
    'CLARINET',
    'SAX_ALTO',
    'TRUMPET',
    'TROMBONE',
    'TUBA',
    'SOUSAPHONE',
    'DRUMS',
];

const LABELS: Record<InstrumentKind, typeof m.instrument_clarinet> = {
    CLARINET: m.instrument_clarinet,
    FLUTE: m.instrument_flute,
    SAX_SOPRANO: m.instrument_saxSoprano,
    SAX_ALTO: m.instrument_saxAlto,
    SAX_TENOR: m.instrument_saxTenor,
    SAX_BARITONE: m.instrument_saxBaritone,
    TRUMPET: m.instrument_trumpet,
    TROMBONE: m.instrument_trombone,
    EUPHONIUM: m.instrument_euphonium,
    TUBA: m.instrument_tuba,
    SOUSAPHONE: m.instrument_sousaphone,
    BANJO: m.instrument_banjo,
    DRUMS: m.instrument_drums,
    BASS_DRUM: m.instrument_bassDrum,
    SNARE_DRUM: m.instrument_snareDrum,
    PERCUSSION: m.instrument_percussion,
    CONDUCTOR: m.instrument_conductor,
};

/** Localized display label for an instrument kind, falling back to the raw value. */
export function instrumentKindLabel(value: string | null | undefined): string {
    if (!value) return '';
    return LABELS[value as InstrumentKind]?.() ?? value;
}

/** An instrument kind's name in each language of the app, in the order of
 *  `locales`. A kind this build does not know keeps its raw value. */
export function instrumentKindNames(value: string): string[] {
    const label = LABELS[value as InstrumentKind];
    return locales.map((locale) => (label ? label({}, { locale }) : value));
}

/** Select options shaped as { id, name } to match the generic list components. */
export function instrumentKindOptions(): { id: string; name: string }[] {
    return INSTRUMENT_KINDS.map((value) => ({
        id: value,
        name: instrumentKindLabel(value),
    }));
}
