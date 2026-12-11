import { readFile } from 'node:fs/promises';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';

const { When, Then } = createBdd(test);

/** The band member the @member scenarios log in as, and the one they must not
 *  learn anything about. */
const OTHER_MEMBER = 'Existing User';

// Worker-scoped like the other step modules: scenarios run sequentially, so the
// download of the current scenario is the only one in flight.
let exportPayload: Record<string, unknown> = {};
let exportFilename = '';

When('I download my data', async ({ page }) => {
    const [download] = await Promise.all([
        page.waitForEvent('download'),
        page.getByRole('button', { name: 'Download my data' }).click(),
    ]);

    exportFilename = download.suggestedFilename();
    const path = await download.path();
    exportPayload = JSON.parse(await readFile(path, 'utf-8'));
});

Then('the export file is named after the day', async () => {
    expect(exportFilename).toMatch(/^fanfaron-export-\d{4}-\d{2}-\d{2}\.json$/);
});

Then('the export holds my account details', async () => {
    const account = exportPayload.account as Record<string, unknown>;
    expect(account.name).toBe('Regular Member');
    expect(account.email).toBeTruthy();
    expect(exportPayload.export_version).toBe(1);
});

Then('the export lists my bands', async () => {
    const bands = exportPayload.bands as Array<Record<string, unknown>>;
    expect(bands.length).toBeGreaterThan(0);
    const membership = bands[0].membership as Record<string, unknown>;
    expect(membership.role).toBe('MEMBER');
});

Then('the export holds nothing about other members', async () => {
    expect(JSON.stringify(exportPayload)).not.toContain(OTHER_MEMBER);
});

Then('the export holds no file contents', async () => {
    // Attachments appear by name only; the export never carries bytes.
    expect(JSON.stringify(exportPayload)).not.toContain('base64');
    const notes = exportPayload.notes as string[];
    expect(notes.join(' ')).toContain('Files are not included');
});
