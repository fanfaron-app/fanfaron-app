/** A file the API serves alongside an event, an announcement or a piece.
 *
 * One declaration rather than one per page. Four pages had written this shape
 * out for themselves, which is fine until the shape changes: adding
 * `thumbnail_url` broke the build in exactly one of the four — the one whose
 * value reached `AttachmentGrid` — and the other three went on compiling while
 * describing something the API no longer returns.
 */
export interface Attachment {
    id: string;
    /** URL of the file itself, signed and good for a few hours. */
    filename: string;
    /** Where the rendered first page is, or null for a kind that never has one.
     *
     * Issued by the API rather than derived from `filename`: the URL is signed,
     * and a signature covers the key, so nothing can be appended to it. Null
     * means no thumbnail will ever exist; a 404 on it means one has not been
     * drawn yet, or turned out to be undrawable. Both show a generic icon. */
    thumbnail_url: string | null;
    /** What the file was called when it was uploaded, shown to the reader. */
    original_name: string;
    content_type: string;
}

/** A sheet-music part: an attachment written for a desk. */
export interface Part extends Attachment {
    label: string | null;
    instrument_ids: string[];
}

/** The voice number in a part's label ("Trompette 2" → 2), or null.
 *  Only a number of one or two digits counts: a year is not a voice. */
export function partVoice(label: string | null): number | null {
    const match = label?.match(/(?<!\d)\d{1,2}(?!\d)/);
    return match ? Number(match[0]) : null;
}

/** Order two parts of the same desk: by voice number, then by label. */
export function compareVoices(a: Part, b: Part): number {
    const voiceA = partVoice(a.label);
    const voiceB = partVoice(b.label);
    if (voiceA !== voiceB) {
        // A part without a number comes first: it is the whole desk's part.
        if (voiceA === null) return -1;
        if (voiceB === null) return 1;
        return voiceA - voiceB;
    }
    return (a.label ?? '').localeCompare(b.label ?? '', undefined, {
        numeric: true,
    });
}
