import { setAriaStrings } from 'svelte-dnd-action';
import * as m from '#lib/paraglide/messages.js';
import { getLocale } from '#lib/paraglide/runtime.js';

// What a screen reader hears while a row is moved by keyboard. The library
// reads the row and list labels from their aria-label, which our lists do not
// set: the grip already gives the row's name, and a row never moves to
// another list. So the messages only give the position.

let appliedFor: string | undefined;

/** Speak the drag and drop messages in the app's language. */
export function translateDndAria(): void {
    // The announcements read the language when they are spoken. The two
    // hidden instructions are written now, so they are written again when
    // the language changed without a reload, as at sign-in.
    const locale = getLocale();
    if (locale === appliedFor) return;
    appliedFor = locale;
    setAriaStrings({
        dragStarted: ({ position, count }) =>
            m.dnd_dragStarted({ position, count }),
        movedToPosition: ({ position, count }) =>
            m.dnd_movedToPosition({ position, count }),
        movedToZoneStart: () => m.dnd_movedToStart(),
        movedToZoneEnd: () => m.dnd_movedToEnd(),
        dropped: ({ position, count }) => m.dnd_dropped({ position, count }),
        // Says Space or Enter: the app keeps the default drag trigger.
        zoneActiveInstruction: m.dnd_instruction(),
        zoneDragDisabledInstruction: m.dnd_disabled(),
    });
}
