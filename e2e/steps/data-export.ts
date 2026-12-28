import { readFile } from 'node:fs/promises';
import { createBdd } from 'playwright-bdd';
import { expect, stored, test } from '../fixtures';

const { When, Then } = createBdd(test);

/** The band member the @member scenarios log in as, and the one they must not
 *  learn anything about. */
const OTHER_MEMBER = 'Existing User';

declare module '../fixtures' {
    interface ScenarioState {
        /** The data export the scenario downloaded. */
        dataExport?: { filename: string; payload: Record<string, unknown> };
    }
}

const DOWNLOADED = 'I download my data';

When(DOWNLOADED, async ({ page, ctx }) => {
    const [download] = await Promise.all([
        page.waitForEvent('download'),
        page.getByRole('button', { name: 'Download my data' }).click(),
    ]);

    const path = await download.path();
    ctx.dataExport = {
        filename: download.suggestedFilename(),
        payload: JSON.parse(await readFile(path, 'utf-8')),
    };
});

Then('the export file is named after the day', async ({ ctx }) => {
    const { filename } = stored(ctx.dataExport, DOWNLOADED);
    expect(filename).toMatch(/^fanfaron-export-\d{4}-\d{2}-\d{2}\.json$/);
});

Then('the export holds my account details', async ({ ctx }) => {
    const exportPayload = stored(ctx.dataExport, DOWNLOADED).payload;
    const account = exportPayload.account as Record<string, unknown>;
    expect(account.name).toBe('Regular Member');
    expect(account.email).toBeTruthy();
    expect(exportPayload.export_version).toBe(2);
});

Then('the export lists my bands', async ({ ctx }) => {
    const exportPayload = stored(ctx.dataExport, DOWNLOADED).payload;
    const bands = exportPayload.bands as Array<Record<string, unknown>>;
    expect(bands.length).toBeGreaterThan(0);
    const membership = bands[0].membership as Record<string, unknown>;
    expect(membership.role).toBe('MEMBER');
});

Then('the export holds nothing about other members', async ({ ctx }) => {
    const exportPayload = stored(ctx.dataExport, DOWNLOADED).payload;
    expect(JSON.stringify(exportPayload)).not.toContain(OTHER_MEMBER);
});

Then('the export holds no file contents', async ({ ctx }) => {
    const exportPayload = stored(ctx.dataExport, DOWNLOADED).payload;
    // Attachments appear by name only; the export never carries bytes.
    expect(JSON.stringify(exportPayload)).not.toContain('base64');
    const notes = exportPayload.notes as string[];
    expect(notes.join(' ')).toContain('Files are not included');
});
