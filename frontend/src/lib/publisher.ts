import { CONTACT_EMAIL } from '#lib/contact.ts';

/** Who publishes and sells Fanfaron.app. The same in every language, so kept
 *  out of the messages. */
export const PUBLISHER = {
    name: 'Éloi Rivard',
    address: '1025 route de la Pinède, Sallegourde, 24700 Saint-Rémy, France',
    phone: '+33 6 01 88 20 21',
    email: CONTACT_EMAIL,
    siren: '521 813 774',
};

/** A phone number as a `tel:` link. */
export function telHref(phone: string): string {
    return `tel:${phone.replaceAll(' ', '')}`;
}
