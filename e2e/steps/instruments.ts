import { createBdd } from 'playwright-bdd';
import { test } from '../fixtures';
import { pickInField } from '../helpers/picker';

const { When } = createBdd(test);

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
