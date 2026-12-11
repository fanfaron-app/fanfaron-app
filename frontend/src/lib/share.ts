/**
 * Sharing an event, a piece, a setlist or an announcement: a short link, sent
 * through the share sheet of the phone, or copied where there is none.
 */
import { Capacitor } from '@capacitor/core';
import { Share } from '@capacitor/share';
import { API_BASE } from '#lib/api.ts';
import * as m from '#lib/paraglide/messages.js';
import { toaster } from '#lib/toast.ts';

export type ShareKind = 'event' | 'piece' | 'setlist' | 'announcement';

export interface ShareTarget {
    /** The band the thing belongs to. */
    slug: string;
    kind: ShareKind;
    id: string;
    /** The code of its short link. Absent from a copy cached before the API
     *  sent it. */
    code?: string;
    title: string;
    /** A line or two under the title, such as the date and place. */
    text?: string;
}

/** The letter of each kind in a short link, such as /e/<code>. */
const LETTERS: Record<ShareKind, string> = {
    event: 'e',
    piece: 'p',
    setlist: 's',
    announcement: 'a',
};

/** Where each kind of thing has its page, under its band. */
const SECTIONS: Record<ShareKind, string> = {
    event: 'events',
    piece: 'partitions',
    setlist: 'partitions/setlists',
    announcement: 'announcements',
};

/** The short link to a thing, or the full address of its page when the code
 *  is not known. The app built for the phone runs on a local address, so the
 *  address of the server is used. */
export function shareUrl(target: ShareTarget): string {
    const origin = API_BASE || window.location.origin;
    if (target.code) return `${origin}/${LETTERS[target.kind]}/${target.code}`;
    return `${origin}/fanfare/${target.slug}/${SECTIONS[target.kind]}/${target.id}`;
}

// Firefox for Android never settles the promise of navigator.share(): its
// share sheet does not report when it closes, whether the user shared or
// cancelled. A navigator allows one share at a time, so every later share in
// the page fails at once with InvalidStateError, until the page reloads.
// https://bugzilla.mozilla.org/show_bug.cgi?id=2063832
//
// A hidden same-origin iframe has its own navigator. User activation from a
// tap also applies to the same-origin child frames that exist at that time.
// So a hidden frame is kept in the page, and a share that hits a stuck
// navigator goes through it.

/** A second tap sooner than this after the first is a double tap: the first
 *  share sheet is still opening. */
const DOUBLE_TAP_MS = 1000;

/** The hidden frame for the next share that hits a stuck navigator. */
let spare: HTMLIFrameElement | null = null;
/** The frame of the last share made through one. Its share never settles. */
let used: HTMLIFrameElement | null = null;
/** When the last share started, in milliseconds. */
let lastShareAt = 0;

/** A hidden frame of this page's origin, with its own navigator. */
function hiddenFrame(): HTMLIFrameElement {
    const frame = document.createElement('iframe');
    frame.hidden = true;
    frame.tabIndex = -1;
    frame.setAttribute('aria-hidden', 'true');
    document.body.append(frame);
    return frame;
}

/** The name of an error. Read by name, not by class: an error from the frame
 *  is a DOMException of the frame's window, not of this one. */
function errorName(err: unknown): string | undefined {
    return (err as { name?: unknown } | null)?.name as string | undefined;
}

/** Copy the link and its text, and say so. */
async function copyLink(data: ShareData) {
    await navigator.clipboard.writeText(
        [data.title, data.text, data.url].filter(Boolean).join('\n'),
    );
    toaster.success({ description: m.share_linkCopied() });
}

/** Share through a hidden frame, as the page's navigator is stuck. If the
 *  frame cannot share either, the link is copied instead. */
async function shareThroughFrame(frame: HTMLIFrameElement, data: ShareData) {
    // The sheet of the share made through the last frame is closed, so that
    // frame can go.
    used?.remove();
    used = frame;
    spare = hiddenFrame();
    try {
        const frameNavigator = frame.contentWindow?.navigator;
        if (!frameNavigator?.share) throw new Error('No share in the frame');
        await frameNavigator.share(data);
    } catch (err) {
        if (errorName(err) === 'AbortError') return;
        await copyLink(data);
    }
}

/** Share through the browser's share sheet. */
async function webShare(data: ShareData): Promise<void> {
    const previous = lastShareAt;
    lastShareAt = Date.now();
    const sharing = navigator.share(data);
    // Created before the next tap, so that tap's activation applies to it.
    const frame = spare ?? hiddenFrame();
    spare = frame;
    try {
        await sharing;
        return;
    } catch (err) {
        if (errorName(err) !== 'InvalidStateError') throw err;
        // A double tap: the sheet of the first tap is the share.
        if (lastShareAt - previous < DOUBLE_TAP_MS) return;
    }
    await shareThroughFrame(frame, data);
}

/** Share a thing: the share sheet of the phone, else the clipboard. Nothing is
 *  awaited before: the browser opens the sheet only right after a tap. */
export async function shareThing(target: ShareTarget): Promise<void> {
    const data = {
        title: target.title,
        text: target.text,
        url: shareUrl(target),
    };
    if (Capacitor.isNativePlatform()) {
        try {
            await Share.share({ ...data, dialogTitle: target.title });
        } catch {
            // Closing the share sheet rejects too, and is no failure. The
            // phone app gives no error that tells the two apart, so it shows
            // none.
        }
        return;
    }
    try {
        if ('share' in navigator) {
            await webShare(data);
        } else {
            await copyLink(data);
        }
    } catch (err) {
        // Closing the share sheet rejects too, and is no failure.
        if (errorName(err) === 'AbortError') return;
        toaster.error({ description: m.share_failed() });
    }
}
