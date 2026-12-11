import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('#lib/api.ts', () => ({
    apiFetch: vi.fn(async () => new Response(null, { status: 200 })),
}));

import { apiFetch } from '#lib/api.ts';
import { resetTimeZoneSync, syncTimeZone } from '#lib/timezone-sync.ts';

/** Make this device report a time zone. */
function deviceIn(timeZone: string) {
    vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions').mockReturnValue({
        timeZone,
    } as Intl.ResolvedDateTimeFormatOptions);
}

/** The time zones sent to the account. */
function sent(): string[] {
    return vi
        .mocked(apiFetch)
        .mock.calls.map(([, init]) => JSON.parse(String(init?.body)).timezone);
}

beforeEach(() => {
    resetTimeZoneSync();
    vi.mocked(apiFetch).mockClear();
});

afterEach(() => {
    vi.restoreAllMocks();
});

describe('syncTimeZone', () => {
    it("gives the account this device's time zone when it has none", () => {
        deviceIn('Europe/Paris');
        syncTimeZone(null);
        expect(sent()).toEqual(['Europe/Paris']);
    });

    it('follows the device when it moved', () => {
        deviceIn('America/New_York');
        syncTimeZone('Europe/Paris');
        expect(sent()).toEqual(['America/New_York']);
    });

    it('sends nothing when the account already has it', () => {
        deviceIn('Europe/Paris');
        syncTimeZone('Europe/Paris');
        expect(sent()).toEqual([]);
    });

    it('sends nothing when the browser does not say', () => {
        deviceIn('');
        syncTimeZone(null);
        expect(sent()).toEqual([]);
    });

    it('syncs once per account signed in', () => {
        deviceIn('Europe/Paris');
        syncTimeZone(null);
        syncTimeZone(null);
        resetTimeZoneSync();
        syncTimeZone(null);
        expect(sent()).toEqual(['Europe/Paris', 'Europe/Paris']);
    });

    it('lets a failed request go', async () => {
        deviceIn('Europe/Paris');
        vi.mocked(apiFetch).mockRejectedValueOnce(new Error('offline'));
        syncTimeZone(null);
        await Promise.resolve();
        expect(sent()).toEqual(['Europe/Paris']);
    });
});
