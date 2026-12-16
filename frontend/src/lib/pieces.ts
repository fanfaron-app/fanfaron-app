import type { Attachment, Part } from '#lib/attachments.ts';
import {
    ALL_INSTRUMENT_KINDS,
    type InstrumentKind,
    instrumentKindNames,
} from '#lib/instruments.ts';
import { foldText } from '#lib/search.ts';

export interface InstrumentOption {
    id: string;
    kind: string;
}

export interface Arranger {
    /** The credited band member, or null when this is a written-down name. */
    musician_id: string | null;
    name: string;
    avatar: string | null;
}

/** The reading context when a tune is opened from a setlist. */
export interface SetlistContext {
    id: string;
    name: string;
    /** The code of its short link. Absent from a copy cached before the API
     *  sent it. */
    share_code?: string;
    position: number;
    size: number;
}

/** A piece as the API serves it, field for field.
 *
 * Written from `_serialize_piece` in the backend rather than inferred from what
 * a page happened to read, which is how a shape like this drifts. */
export interface PieceDetail {
    id: string;
    title: string;
    composer: string | null;
    /** The code of its short link. Absent from a copy cached before the API
     *  sent it. */
    share_code?: string;
    arrangers: Arranger[];
    can_edit: boolean;
    /** What the band notes about it, in Markdown; null when nothing is. */
    notes: string | null;
    /** How long the band plays it, in seconds; null when nobody has said.
     *  Absent from a copy cached before the API sent it. */
    duration_seconds?: number | null;
    /** False once the band no longer plays it. */
    is_active: boolean;
    parts: Part[];
    attachments: Attachment[];
    created_at: string;
    updated_at: string;
}

/** A piece as its page fetches it: the piece, its neighbours in the order it
 *  was opened in, and the setlist it is read in, if any. */
export interface PieceDetailResponse extends PieceDetail {
    previous_id: string | null;
    next_id: string | null;
    setlist?: SetlistContext | null;
}

/** The props of the piece page: the band context of its load, and the piece.
 *  Without `neighbors`, the page offers no previous or next piece. */
export function pieceDetailData<C extends object>(
    context: C,
    piece: PieceDetailResponse,
    neighbors = true,
) {
    return {
        ...context,
        piece,
        setlist: piece.setlist ?? null,
        previousId: neighbors ? piece.previous_id : null,
        nextId: neighbors ? piece.next_id : null,
    };
}

/** Pack the credits for the multipart form field the API reads them from.
 *
 * A member is sent as an id and nothing else: their name and avatar shown in
 * the form are read off their profile, and echoing them back would freeze a
 * copy of both at the moment of the edit. */
export function serializeArrangers(arrangers: Arranger[]): string {
    return JSON.stringify(
        arrangers.map((arranger) =>
            arranger.musician_id
                ? { musician_id: arranger.musician_id }
                : { name: arranger.name },
        ),
    );
}

function escapeRegExp(value: string): string {
    return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// Names a file uses that are no label of the app: common abbreviations, and
// the words for a full score, which is the conductor's.
const ALIASES: Partial<Record<InstrumentKind, string[]>> = {
    TRUMPET: ['tpt', 'trp', 'cornet', 'bugle', 'flugelhorn'],
    TROMBONE: ['trb', 'tbn'],
    CLARINET: ['cl', 'clar'],
    SAX_ALTO: ['asax', 'alto sax', 'sax alto'],
    SAX_TENOR: ['tsax', 'tenor sax', 'sax tenor'],
    SAX_BARITONE: ['bsax', 'bari sax', 'sax baryton'],
    SAX_SOPRANO: ['soprano sax', 'sax soprano'],
    EUPHONIUM: ['euph'],
    SOUSAPHONE: ['sousa', 'soubassophone'],
    PERCUSSION: ['perc'],
    CONDUCTOR: ['score', 'full score', 'partitur', 'direction', 'conducteur'],
};

/** Whether a folded file name holds a name, on word boundaries. */
function names(base: string, name: string): boolean {
    const folded = foldText(name).trim();
    if (!folded) return false;
    return new RegExp(`(^|[^a-z0-9])${escapeRegExp(folded)}([^a-z0-9]|$)`).test(
        base,
    );
}

/**
 * Guess which instruments a part file targets, from the instrument names in
 * its file name (accent- and case-insensitive, on word boundaries). The name
 * of each instrument in every language of the app counts, and a few aliases:
 * "Posaune" and "Trb" are the trombone in a French band. An instrument of the
 * line-up comes back by id, any other of the catalog by kind.
 */
export function guessInstruments(
    filename: string,
    lineUp: InstrumentOption[],
): { ids: string[]; kinds: InstrumentKind[] } {
    const base = foldText(filename.replace(/\.[^.]+$/, ''));
    const ids: string[] = [];
    const kinds: InstrumentKind[] = [];
    for (const kind of ALL_INSTRUMENT_KINDS) {
        const candidates = [
            ...instrumentKindNames(kind),
            ...(ALIASES[kind] ?? []),
        ];
        if (!candidates.some((name) => names(base, name))) continue;
        const inst = lineUp.find((i) => i.kind === kind);
        if (inst) ids.push(inst.id);
        else kinds.push(kind);
    }
    return { ids, kinds };
}
