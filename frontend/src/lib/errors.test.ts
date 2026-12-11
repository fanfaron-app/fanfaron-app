import { describe, expect, it } from 'vitest';
import { apiErrorMessage, readApiError } from './errors';

const fallback = () => 'fallback';

describe('apiErrorMessage', () => {
    it('localizes a known code and never shows the English detail', () => {
        expect(
            apiErrorMessage(
                { detail: 'Server wording', code: 'phone_not_mobile' },
                fallback,
            ),
        ).toBe('Please use a mobile phone number.');
    });

    it('fills the message with the params the API sends', () => {
        expect(
            apiErrorMessage(
                { code: 'too_many_attachments', params: { max: 10 } },
                fallback,
            ),
        ).toBe('At most 10 attachments.');
    });

    it('names an unnamed file instead of printing nothing', () => {
        expect(
            apiErrorMessage(
                { code: 'pdf_required', params: { name: '' } },
                fallback,
            ),
        ).toBe('This file is not a PDF file.');
    });

    it('falls back when there is no known code', () => {
        expect(apiErrorMessage({ detail: 'Invalid cursor' }, fallback)).toBe(
            'fallback',
        );
        expect(apiErrorMessage({ code: 'from_a_newer_api' }, fallback)).toBe(
            'fallback',
        );
        // An inherited key must not pass for a code.
        expect(apiErrorMessage({ code: 'toString' }, fallback)).toBe(
            'fallback',
        );
        expect(apiErrorMessage(null, fallback)).toBe('fallback');
    });
});

describe('readApiError', () => {
    it('falls back on a body that is not JSON', async () => {
        const response = new Response('<html>502 Bad Gateway</html>', {
            status: 502,
        });
        expect(await readApiError(response, fallback)).toBe('fallback');
    });

    it('localizes a JSON body', async () => {
        const response = Response.json(
            { detail: 'x', code: 'invalid_code' },
            { status: 400 },
        );
        expect(await readApiError(response, fallback)).toBe(
            'Invalid or expired code',
        );
    });
});
