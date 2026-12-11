import { describe, expect, it } from 'vitest';
import {
    SCRUBBED,
    scrubBreadcrumb,
    scrubDeep,
    scrubText,
} from './sentry-scrub';

describe('scrubText', () => {
    it.each([
        ['Unknown user anne@example.org', `Unknown user ${SCRUBBED}`],
        ['No SMS to +33612345678 today', `No SMS to ${SCRUBBED} today`],
        ['Call 06 12 34 56 78 now', `Call ${SCRUBBED} now`],
        ['Call +33 6 12 34 56 78', `Call ${SCRUBBED}`],
        ['Call 06.12.34.56.78', `Call ${SCRUBBED}`],
        [
            'https://fanfaron.app/join/Ab3_x-9KqLmNoPqRsTuVwX',
            `https://fanfaron.app/join/${SCRUBBED}`,
        ],
        [
            '/api/invitations/link/Ab3_x-9KqLmNoPqRsTuVwX/redeem',
            `/api/invitations/link/${SCRUBBED}/redeem`,
        ],
        [
            '/api/calendar/user/Zz9-tokenTOKEN_42.ics',
            `/api/calendar/user/${SCRUBBED}.ics`,
        ],
        [
            '/api/calendar/fanfare/Zz9-tokenTOKEN_42/confirmed.ics',
            `/api/calendar/fanfare/${SCRUBBED}/confirmed.ics`,
        ],
    ])('scrubs %s', (text, expected) => {
        expect(scrubText(text)).toBe(expected);
    });

    it.each([
        '/fanfare/les-copains/events/0190a1b2-0000-7000-8000-000000000000',
        'release 1795123281441',
        '2026-11-19T21:11:49.914Z',
    ])('leaves %s alone', (text) => {
        expect(scrubText(text)).toBe(text);
    });
});

describe('scrubDeep', () => {
    it('scrubs every string of an event, keys included', () => {
        const event = {
            level: 'error',
            count: 2,
            request: { url: 'https://fanfaron.app/join/Ab3_x-9KqLmNoPqRsT' },
            breadcrumbs: [{ message: 'anne@example.org', data: null }],
            extra: { 'anne@example.org': true },
        };

        expect(scrubDeep(event)).toEqual({
            level: 'error',
            count: 2,
            request: { url: `https://fanfaron.app/join/${SCRUBBED}` },
            breadcrumbs: [{ message: SCRUBBED, data: null }],
            extra: { [SCRUBBED]: true },
        });
    });
});

describe('scrubBreadcrumb', () => {
    it('scrubs the texts and drops the raw console arguments', () => {
        const cyclic: Record<string, unknown> = {};
        cyclic.self = cyclic;

        const breadcrumb = scrubBreadcrumb({
            category: 'console',
            message: 'Error: no account for anne@example.org',
            data: {
                arguments: [new Error('anne@example.org'), cyclic],
                url: '/api/invitations/link/Ab3_x-9KqLmNoPqRsT',
                status_code: 404,
            },
        });

        expect(breadcrumb).toEqual({
            category: 'console',
            message: `Error: no account for ${SCRUBBED}`,
            data: {
                url: `/api/invitations/link/${SCRUBBED}`,
                status_code: 404,
            },
        });
    });

    it('keeps a breadcrumb without message or data', () => {
        expect(scrubBreadcrumb({ category: 'ui.click' })).toEqual({
            category: 'ui.click',
        });
    });
});
