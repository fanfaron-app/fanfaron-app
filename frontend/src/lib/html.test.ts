import { describe, expect, it } from 'vitest';
import { escapeHtml } from '#lib/html.ts';

describe('escapeHtml', () => {
    it('escapes the characters that open markup', () => {
        expect(escapeHtml('<img src=x onerror="a()">')).toBe(
            '&lt;img src=x onerror=&quot;a()&quot;&gt;',
        );
    });

    it('escapes ampersands and single quotes', () => {
        expect(escapeHtml("Tom & Jerry's band")).toBe(
            'Tom &amp; Jerry&#39;s band',
        );
    });

    it('leaves plain text as it is', () => {
        expect(escapeHtml('Les Pistons Pressés')).toBe('Les Pistons Pressés');
    });
});
