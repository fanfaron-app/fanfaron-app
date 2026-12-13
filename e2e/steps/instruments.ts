import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { test } from '../fixtures';
import { pickInField } from '../helpers/picker';

const { Given, When } = createBdd(test);

Given(
    'the band plays only the {word}',
    async ({ workerServers }, name: string) => {
        // The other instruments stay for their sheet music, off the line-up.
        const db = new Database(workerServers.dbPath);
        try {
            db.prepare(
                `UPDATE instrument SET on_line_up = 0
                 WHERE kind != ? AND fanfare_id =
                     (SELECT id FROM fanfare WHERE name = 'Test Fanfare')`,
            ).run(name.toUpperCase());
        } finally {
            db.close();
        }
    },
);

When(
    'I click {string} for instrument {string}',
    async ({ page }, buttonName: string, instrumentName: string) => {
        // Instruments render as rows in a divide-y list; the accessible name comes
        // from the aria-label. Edit navigates (a link), Delete opens a dialog (a
        // button), so match either role.
        const instrumentRow = page
            .locator('[class*="divide-y"] > div')
            .filter({ hasText: instrumentName });
        await instrumentRow
            .getByRole('button', { name: buttonName })
            .or(instrumentRow.getByRole('link', { name: buttonName }))
            .click();
    },
);

When('I select the instrument {string}', async ({ page }, value: string) => {
    await pickInField(page, 'Instrument', value);
});
