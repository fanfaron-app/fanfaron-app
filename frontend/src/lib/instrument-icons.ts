import type { InstrumentKind } from '#lib/instruments.ts';

/**
 * One drawing per instrument kind: the inside of a 24×24 Lucide-style SVG
 * (stroke only, `currentColor`, width 2, round caps and joins).
 *
 * Typed by kind, so a kind added to the catalog without a drawing fails the
 * build. The snare drum is Lucide's own "drum", and the vocals its
 * "mic-vocal" (ISC licence).
 */
export const INSTRUMENT_ICONS: Record<InstrumentKind, string> = {
    CLARINET:
        '<path d="M3.2 2 6.6 4.4 17.1 14.9q1.8 1.7 4.9 2.1l-5 5q-.4-3.1-2.1-4.9L4.4 6.6 2 3.2Z"/><path d="m6.6 4.4-2.2 2.2"/><path d="m8.1 5.9-2.2 2.2"/><path d="m13.2 8.8-2.4 2.4"/><path d="m15.7 11.3-2.4 2.4"/><path d="M14.2 5.8h.01"/><path d="M16.7 8.3h.01"/>',
    FLUTE: '<path d="M19.5 2.5a1.4 1.4 0 0 1 2 2L4.5 21.5a1.4 1.4 0 0 1-2-2Z"/><path d="M16.5 7.5h.01"/><path d="M13 11h.01"/><path d="M10.5 13.5h.01"/><path d="M8 16h.01"/><path d="m17 3 4 4"/>',
    SAX_SOPRANO:
        '<path d="m2 2 1.5 1.5"/><path d="M5 3.5 19 16l2.8 1.2-4.6 4.6L16 19 3.5 5Z"/><path d="M10.9 5.4h.01"/><path d="M13.7 7.9h.01"/><path d="M16.5 10.4h.01"/>',
    SAX_ALTO:
        '<path d="M9.5 8V6.5a2 2 0 0 0-2-2c-.8 0-1.4.4-1.8 1"/><path d="M5.4 5.1 3.6 6.9l.6.6L6 5.7Z"/><path d="M9.5 8V18a2 2 0 0 0 4 0v-.5"/><path d="M13.5 17.5V11l5.5 2c-1.8.3-3.2.9-4 2.1-.7 1-1.2 1.6-1.5 2.4"/><path d="M6.8 10.5h.01"/><path d="M6.8 13.5h.01"/><path d="M6.8 16.5h.01"/>',
    SAX_TENOR:
        '<path d="M9 7V4.5C9 3 8.4 2.2 7.3 2.2c-.9 0-1.6.6-2.3.8"/><path d="M5 2.6 2.4 2.8v.6l2.6.1Z"/><path d="M9 7V18a2 2 0 0 0 4 0v-.5"/><path d="M13 17.5V9.5l6 2.2c-2 .3-3.5 1-4.4 2.3-.8 1.1-1.3 2.3-1.6 3.5"/><path d="M6.3 10h.01"/><path d="M6.3 13h.01"/><path d="M6.3 16h.01"/>',
    SAX_BARITONE:
        '<path d="M9 9V4.5a2 2 0 0 1 4 0V7"/><path d="M9 6H5"/><path d="M5 5.5 2.5 5.7v.8L5 6.5Z"/><path d="M9 9V18a2 2 0 0 0 4 0v-.5"/><path d="M13 17.5V10.5l6 2.2c-2 .3-3.5 1-4.4 2-.8.8-1.3 1.8-1.6 2.8"/><path d="M6.3 11.5h.01"/><path d="M6.3 14.5h.01"/>',
    TRUMPET:
        '<path d="M2 10v4"/><path d="M2 12h15"/><path d="M17 12c2 0 3.5-1.5 5-5v10c-1.5-3.5-3-5-5-5"/><path d="M7 12v3a2 2 0 0 0 2 2h4a2 2 0 0 0 2-2v-3"/><path d="M7 8.5V12"/><path d="M11 8.5V17"/><path d="M15 8.5V12"/><path d="M6.1 8.5h1.8"/><path d="M10.1 8.5h1.8"/><path d="M14.1 8.5h1.8"/>',
    TROMBONE:
        '<path d="M11 6c2 0 3.6-1.3 5-4v8c-1.4-2.7-3-4-5-4"/><path d="M11 6H5a3 3 0 0 0 0 6h14.5a2.5 2.5 0 0 1 0 5H7"/><path d="M9 12v5"/>',
    BASS_TROMBONE:
        '<path d="M11 6c2.6 0 4.8-1.3 6.5-4v8C15.8 7.3 13.6 6 11 6"/><path d="M11 6H5a3 3 0 0 0 0 6h14.5a2.5 2.5 0 0 1 0 5H7"/><path d="M9 12v5"/><path d="M5.5 6a2 2 0 1 1 3 0"/>',
    EUPHONIUM:
        '<path d="M10 2h7"/><path d="M10 2c1.93.8 3.15 3.01 3.5 7"/><path d="M17 2c-1.93.8-3.15 3.01-3.5 7"/><path d="M13.5 9v7a3.5 3.5 0 0 1-7 0V8.5A2.5 2.5 0 0 1 9 6h.5"/><path d="M10 9.5v5"/><path d="M13.5 11.5h4"/><path d="M17.5 10v3"/>',
    TUBA: '<path d="M9 2h12.5"/><path d="M21.5 2C18.5 3 17 6.5 17 11v4.5a6.5 6.5 0 0 1-13 0V8a3 3 0 0 1 3-3h3"/><path d="M9 2c2.5.6 4 2.6 4 6.5V10"/><path d="M7 9v5a3 3 0 0 0 6 0v-1"/><path d="M13 11.5h7"/><path d="M20 10v3"/>',
    SOUSAPHONE:
        '<circle cx="8" cy="16" r="5.5"/><circle cx="16" cy="8" r="5.5"/><circle cx="16" cy="8" r="2.2"/><path d="M4.56 20.29 12.29 12.56"/><path d="M6.98 21.4 13.4 14.98"/>',
    BANJO: '<circle cx="8" cy="16" r="6"/><circle cx="8" cy="16" r="2"/><path d="m12.5 11.5 5.5-5.5"/><path d="m17 4 1.5-1.5 3 3L20 7"/><path d="m14 7.5 1.5 1.5"/>',
    DOUBLE_BASS:
        '<path d="M14.5 9.5 C16.1 11.1 16.3 13.2 15 14.5 C14.1 15.4 12.8 14.9 12.1 15.6 C11.3 16.3 12.3 18.6 10.6 20.3 C8.9 22 6.6 21.3 4.7 19.3 C2.7 17.4 2 15.1 3.7 13.4 C5.4 11.7 7.7 12.7 8.4 11.9 C9.1 11.2 8.6 9.9 9.5 9 C10.8 7.7 12.9 7.9 14.5 9.5 Z"/><path d="M22 2 L10.6 13.4"/><path d="M7 13.8 L5.1 15.8"/><path d="M10.2 17 L8.2 18.9"/><path d="M19.2 2.2 L20.5 3.5"/><path d="M18.8 5.2 L20.1 6.5"/><path d="M4.7 19.3 L3.6 20.4"/>',
    ACCORDION:
        '<rect x="2" y="3" width="4" height="18" rx="1"/><rect x="18" y="3" width="4" height="18" rx="1"/><path d="M6 6.5 9 5l3 1.5L15 5l3 1.5"/><path d="M6 17.5 9 19l3-1.5 3 1.5 3-1.5"/><path d="M9 5v14"/><path d="M15 5v14"/><path d="M4 8h.01"/><path d="M4 12h.01"/><path d="M4 16h.01"/><path d="M20 8h.01"/><path d="M20 12h.01"/><path d="M20 16h.01"/>',
    VOCALS: '<path d="m11 7.601-5.994 8.19a1 1 0 0 0 .1 1.298l.817.818a1 1 0 0 0 1.314.087L15.09 12"/><path d="M16.5 21.174C15.5 20.5 14.372 20 13 20c-2.058 0-3.928 2.356-6 2s-2.775-3.369-1.5-4.5"/><circle cx="16" cy="7" r="5"/>',
    DRUMS: '<circle cx="12" cy="15.5" r="5.5"/><path d="M4.5 10 9 9l.6 3.5"/><path d="M19.5 10 15 9l-.6 3.5"/><path d="M2 4.5 7.5 3"/><path d="M4.5 4v13"/><path d="m4.5 17-2 4"/><path d="m4.5 17 2 4"/><path d="M16.5 3.5h5.5"/><path d="M19.5 3.5V17"/><path d="m19.5 17-2 4"/><path d="m19.5 17 2 4"/>',
    BASS_DRUM:
        '<ellipse cx="7" cy="12" rx="4" ry="8"/><path d="M7 4h9a4 8 0 0 1 0 16H7"/><path d="M11 8h7.5"/><path d="M11 16h7.5"/>',
    SNARE_DRUM:
        '<path d="m2 2 8 8"/><path d="m22 2-8 8"/><ellipse cx="12" cy="9" rx="10" ry="5"/><path d="M7 13.4v7.9"/><path d="M12 14v8"/><path d="M17 13.4v7.9"/><path d="M2 9v8a10 5 0 0 0 20 0V9"/>',
    PERCUSSION:
        '<path d="M6.22 2.57A4.5 3.5 80 0 0 7.78 11.43A4.5 3.5 80 0 0 6.22 2.57Z"/><path d="M17.78 2.57A4.5 3.5 100 0 0 16.22 11.43A4.5 3.5 100 0 0 17.78 2.57Z"/><path d="m7.78 11.43 1.5 9.07"/><path d="m16.22 11.43-1.5 9.07"/>',
    // A score with a baton across its corner.
    CONDUCTOR:
        '<path d="M4 4h10a2 2 0 0 1 2 2v14H6a2 2 0 0 1-2-2Z"/><path d="M7 9h6"/><path d="M7 12h6"/><path d="M7 15h4"/><path d="m15 13 6-11"/>',
};
