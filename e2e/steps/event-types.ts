import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { openSheet, pickerField, pickInField } from '../helpers/picker';

const { Then, When } = createBdd(test);

Then('I see the {string} label', async ({ page }, text: string) => {
    await expect(
        page.locator('label, legend, .field-label', { hasText: text }).first(),
    ).toBeVisible();
});

Then(
    'the event type dropdown contains {string}',
    async ({ page }, optionText: string) => {
        await pickerField(page, 'Event type').click();
        await expect(
            openSheet(page).getByText(optionText, { exact: true }),
        ).toBeVisible();
        await page.keyboard.press('Escape');
        await expect(openSheet(page)).toHaveCount(0);
    },
);

When(
    'I select {string} in the event type dropdown',
    async ({ page }, optionText: string) => {
        await pickInField(page, 'Event type', optionText);
    },
);

When(
    'I select the empty option in the event type dropdown',
    async ({ page }) => {
        await pickInField(page, 'Event type', '— None —');
    },
);
