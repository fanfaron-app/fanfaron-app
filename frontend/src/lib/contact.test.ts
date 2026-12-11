import { describe, expect, it } from 'vitest';
import { CONTACT_EMAIL, contactMailto } from './contact';

describe('contactMailto', () => {
    it('opens a mail to the contact address with the subject and body', () => {
        const link = contactMailto(
            'Créer une fanfare',
            'Mon compte : +33 6 12\nNom : ',
        );
        expect(link.startsWith(`mailto:${CONTACT_EMAIL}?`)).toBe(true);
        const params = new URLSearchParams(link.split('?')[1]);
        expect(params.get('subject')).toBe('Créer une fanfare');
        expect(params.get('body')).toBe('Mon compte : +33 6 12\r\nNom : ');
        expect(link).not.toContain('+');
        expect(link).toContain('%2B33');
    });
});
