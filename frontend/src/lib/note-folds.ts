/** The notes a musician unfolded, kept on this device, event by event.
 *
 *  A note opened once stays open when the musician comes back to the event,
 *  until its text changes: then it folds again, so the change shows. Only
 *  the last NOTES_KEPT notes are kept. */

/** The key of the unfolded notes in local storage. */
export const NOTE_FOLDS_KEY = 'unfolded-notes';

/** How many unfolded notes are kept; older ones fold again. */
export const NOTES_KEPT = 50;

/** One unfolded note: which one, and a fingerprint of its text. */
interface UnfoldedNote {
    note: string;
    text: string;
}

/** A short fingerprint of a text (FNV-1a), to tell when notes change. */
export function fingerprint(text: string): string {
    let hash = 0x811c9dc5;
    for (let i = 0; i < text.length; i++) {
        hash ^= text.charCodeAt(i);
        hash = Math.imul(hash, 0x01000193);
    }
    return (hash >>> 0).toString(36);
}

/** The unfolded notes stored on this device, oldest first. */
function stored(): UnfoldedNote[] {
    try {
        const raw = JSON.parse(localStorage.getItem(NOTE_FOLDS_KEY) ?? '[]');
        return Array.isArray(raw)
            ? raw.filter(
                  (item): item is UnfoldedNote =>
                      typeof item?.note === 'string' &&
                      typeof item?.text === 'string',
              )
            : [];
    } catch {
        return [];
    }
}

/** Whether the note `note` was left unfolded with this very text. */
export function wasUnfolded(note: string, text: string): boolean {
    const print = fingerprint(text);
    return stored().some((item) => item.note === note && item.text === print);
}

/** Keep whether the note `note`, with this text, is unfolded. */
export function rememberFold(note: string, text: string, unfolded: boolean) {
    const others = stored().filter((item) => item.note !== note);
    const next = unfolded
        ? [...others, { note, text: fingerprint(text) }].slice(-NOTES_KEPT)
        : others;
    try {
        localStorage.setItem(NOTE_FOLDS_KEY, JSON.stringify(next));
    } catch {
        // Storage blocked: the note stays as it is until the page changes.
    }
}
