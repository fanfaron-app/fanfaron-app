/** The address people write to about the app itself. */
export const CONTACT_EMAIL = 'contact@fanfaron.app';

/** A mailto link to the contact address, with a subject and a body ready.
 *  Line breaks become CRLF (RFC 6068 §5). */
export function contactMailto(subject: string, body: string): string {
    const crlf = body.replace(/\r?\n/g, '\r\n');
    return `mailto:${CONTACT_EMAIL}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(crlf)}`;
}
