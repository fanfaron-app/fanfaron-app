import { describe, expect, it } from 'vitest';
import { GET } from './+server.ts';

describe('manifest.webmanifest', () => {
    it('serves the English manifest at the old address', async () => {
        // biome-ignore lint/suspicious/noExplicitAny: the handler reads nothing.
        const response = await GET({} as any);
        expect(response.headers.get('content-type')).toBe(
            'application/manifest+json',
        );
        const body = await response.json();
        expect(body.id).toBe('/');
        expect(body.lang).toBe('en');
    });
});
