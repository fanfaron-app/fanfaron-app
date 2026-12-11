import { Check, X } from '@lucide/svelte';
import * as m from '#lib/paraglide/messages.js';

/** The three answers a musician can give, in the order they are always shown. */
export const ATTENDANCE_STATUSES = ['PRESENT', 'MAYBE', 'ABSENT'] as const;

export type AttendanceStatus = (typeof ATTENDANCE_STATUSES)[number];

interface StatusStyle {
    value: AttendanceStatus;
    /** MAYBE has no glyph in the icon set and falls back to `symbol`. */
    icon: typeof Check | null;
    symbol?: string;
    /** The tinted, outlined look of the selected square. */
    chip: string;
}

// Full class strings, because Tailwind's scanner only sees literals.
export const ATTENDANCE_STYLES: StatusStyle[] = [
    {
        value: 'PRESENT',
        icon: Check,
        chip: 'border-success-500 bg-success-500/10 text-success-700-300',
    },
    {
        value: 'MAYBE',
        icon: null,
        symbol: '?',
        chip: 'border-warning-500 bg-warning-500/10 text-warning-700-300',
    },
    {
        value: 'ABSENT',
        icon: X,
        chip: 'border-error-500 bg-error-500/10 text-error-700-300',
    },
];

/** Resolved at call time so the label follows a locale change. */
export function attendanceLabel(status: string): string {
    switch (status) {
        case 'PRESENT':
            return m.status_present();
        case 'MAYBE':
            return m.status_maybe();
        case 'ABSENT':
            return m.status_absent();
        case 'NOT_ANSWERED':
            return m.status_noResponse();
        default:
            return status;
    }
}

/** Whether an answer means the musician plays: present, or maybe. Only then
 *  does the instrument of the answer show. */
export function playsAt(status: string | null | undefined): boolean {
    return status === 'PRESENT' || status === 'MAYBE';
}
