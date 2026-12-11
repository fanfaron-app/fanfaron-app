import type { Breadcrumb } from '@sentry/sveltekit';

/** What replaces a scrubbed value, as on the backend. */
export const SCRUBBED = '[Filtered]';

// The backend's `redact` patterns, in observability.py, with phone numbers as
// people type them: the backend only sees them normalised, the browser sees
// "06 12 34 56 78" or "+33 6 12 34 56 78". The guards keep a run of digits
// inside an id, such as a UUID, out of it.
const EMAIL = /[\w.+-]+@[\w-]+\.[\w.-]+/g;
const PHONE = /(?<![\w-])(?:\+\d{1,3}|0)(?:[\s.-]?\d){8,13}(?![\w-])/g;

// Secrets carried in a path: an invitation link, and a calendar feed. Each one
// lets whoever reads it in, so none may reach a Sentry event.
const PATH_SECRETS: [RegExp, string][] = [
    [/\/(join|link)\/[^/?#\s"']+/g, `/$1/${SCRUBBED}`],
    [/\/[^/?#\s"']+((?:\/confirmed)?\.ics)\b/g, `/${SCRUBBED}$1`],
];

/** A text with its e-mails, phone numbers and path secrets replaced. */
export function scrubText(text: string): string {
    let scrubbed = text.replace(EMAIL, SCRUBBED).replace(PHONE, SCRUBBED);
    for (const [pattern, replacement] of PATH_SECRETS) {
        scrubbed = scrubbed.replace(pattern, replacement);
    }
    return scrubbed;
}

/** A copy of a value with every string in it scrubbed, keys included. For an
 *  event, which Sentry has already normalised: plain data, no cycles. */
export function scrubDeep<T>(value: T): T {
    if (typeof value === 'string') {
        return scrubText(value) as T;
    }
    if (Array.isArray(value)) {
        return value.map(scrubDeep) as T;
    }
    if (value && typeof value === 'object') {
        return Object.fromEntries(
            Object.entries(value).map(([key, item]) => [
                scrubText(key),
                scrubDeep(item),
            ]),
        ) as T;
    }
    return value;
}

/** A breadcrumb with its texts scrubbed.
 *
 * Breadcrumbs reach this before Sentry normalises them, so their data may hold
 * live objects: an Error, a cyclic state graph. Only strings are scrubbed. The
 * raw arguments of a console call are dropped: the message already holds their
 * text. */
export function scrubBreadcrumb(breadcrumb: Breadcrumb): Breadcrumb {
    const scrubbed = { ...breadcrumb };
    if (typeof scrubbed.message === 'string') {
        scrubbed.message = scrubText(scrubbed.message);
    }
    if (scrubbed.data && typeof scrubbed.data === 'object') {
        scrubbed.data = Object.fromEntries(
            Object.entries(scrubbed.data)
                .filter(([key]) => key !== 'arguments')
                .map(([key, item]) => [
                    key,
                    typeof item === 'string' ? scrubText(item) : item,
                ]),
        );
    }
    return scrubbed;
}
