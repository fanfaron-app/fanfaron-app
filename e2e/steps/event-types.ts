import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { onScreen } from '../helpers/locate';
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

When('I open the event type dropdown', async ({ page }) => {
    await pickerField(page, 'Event type').click();
    await expect(openSheet(page)).toBeVisible();
});

Then('the event type list ends at its bottom edge', async ({ page }) => {
    const list = openSheet(page).getByRole('group', { name: 'Event type' });
    await expect(list.getByText('Inter-band', { exact: true })).toBeVisible();
    // The room between the last row and the list's bottom padding. A list
    // stretched past its rows leaves a blank there.
    const blank = () =>
        list.evaluate((node) => {
            const last = node.lastElementChild as HTMLElement;
            const padding = Number.parseFloat(
                getComputedStyle(node).paddingBottom,
            );
            return (
                node.getBoundingClientRect().bottom -
                last.getBoundingClientRect().bottom -
                padding
            );
        });
    await expect.poll(async () => Math.abs(await blank())).toBeLessThan(1);
});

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

// The type shows under the event's name. The list beside it shows the type
// too, so look in the detail pane only.
Then('the event {string} has no type', async ({ page }, name: string) => {
    await expect(page.getByRole('heading', { level: 1, name })).toBeVisible();
    const pane = page.locator('[data-detail-pane]');
    await expect(
        onScreen(page, pane.getByText('Rehearsal', { exact: true })),
    ).toHaveCount(0);
});
