import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    findEventId,
    getFanfareSlug,
    getMusicianIdByName,
    setAttendanceDirectly,
    setEventMeal,
    setLogistics,
} from '../helpers/db';
import { pickerField, pickInField } from '../helpers/picker';
import { afterSave } from '../helpers/saving';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

const EMAIL_BY_NAME: Record<string, string> = {
    'Existing User': 'existing@example.com',
    'Regular Member': 'member@example.com',
};

// The size and the diet live on the account, which every scenario of a worker
// shares, so each one states both rather than relying on what the previous
// scenario left behind.
Given(
    '{string} wears the {word} cut in size {word}',
    async ({ workerServers }, musician: string, cut: string, size: string) => {
        setLogistics(workerServers.dbPath, EMAIL_BY_NAME[musician], {
            cut: cut.toUpperCase(),
            size: size.toUpperCase(),
        });
    },
);

Given(
    '{string} eats {word}',
    async ({ workerServers }, musician: string, diet: string) => {
        setLogistics(workerServers.dbPath, EMAIL_BY_NAME[musician], {
            diet: diet.toUpperCase(),
        });
    },
);

Given('{string} has given no diet', async ({ workerServers }, musician) => {
    setLogistics(workerServers.dbPath, EMAIL_BY_NAME[musician], { diet: null });
});

Given('{string} provides a meal', async ({ workerServers }, event: string) => {
    const eventId = findEventId(workerServers.dbPath, fanfareSlug, event);
    if (!eventId) throw new Error(`No event named ${event}`);
    setEventMeal(workerServers.dbPath, eventId, true);
});

/** The row of my meal in "My participation". Visible only: the swipe
 *  previews hold the neighbouring events. */
function myMealRow(page: Page) {
    return page.locator('[data-my-diet]').filter({ visible: true });
}

Then('my meal row asks for my diet', async ({ page }) => {
    await expect(myMealRow(page)).toContainText('Tell us your diet');
});

When('I give my diet as {string}', async ({ page }, diet: string) => {
    await myMealRow(page).click();
    await page
        .getByRole('dialog')
        .getByRole('button', { name: diet, exact: true })
        .click();
});

Then('my meal row says {string}', async ({ page }, diet: string) => {
    await expect(myMealRow(page)).toContainText(diet);
});

Then('the event shows no meal', async ({ page }) => {
    await expect(
        page.getByRole('heading', { name: 'My participation' }).first(),
    ).toBeVisible();
    await expect(
        page
            .locator('[data-meal-total], [data-my-diet]')
            .filter({ visible: true }),
    ).toHaveCount(0);
});

Given(
    '{string} is going to {string}',
    async ({ workerServers }, musician: string, event: string) => {
        const eventId = findEventId(workerServers.dbPath, fanfareSlug, event);
        if (!eventId) throw new Error(`No event named ${event}`);
        setAttendanceDirectly(
            workerServers.dbPath,
            getMusicianIdByName(workerServers.dbPath, musician, fanfareSlug),
            eventId,
            'PRESENT',
        );
    },
);

Given('I navigate to my practical details', async ({ page }) => {
    await page.goto('/settings/personal');
});

/** The answers of a field drawn as segmented buttons, which a second tap
 *  clears: toggle buttons in a group labelled with the field. */
function answers(page: Page, field: string) {
    return page.getByRole('group', { name: field, exact: true });
}

When(
    /^I choose "([^"]+)"(?: again)? for "([^"]+)"$/,
    async ({ page }, answer: string, field: string) => {
        await afterSave(page, () =>
            answers(page, field)
                .getByRole('button', { name: answer, exact: true })
                .click(),
        );
    },
);

When('I pick the size {string}', async ({ page }, size: string) => {
    await afterSave(page, () => pickInField(page, 'Garment size', size));
});

Then(
    '{string} is chosen for {string}',
    async ({ page }, answer: string, field: string) => {
        await expect(
            answers(page, field).getByRole('button', {
                name: answer,
                exact: true,
            }),
        ).toHaveAttribute('aria-pressed', 'true');
    },
);

Then('nothing is chosen for {string}', async ({ page }, field: string) => {
    const group = answers(page, field);
    await expect(group.getByRole('button').first()).toBeVisible();
    await expect(group.locator('[aria-pressed="true"]')).toHaveCount(0);
});

Then(
    'the {string} combobox reads {string}',
    async ({ page }, label: string, value: string) => {
        // A native select, or a field that opens a picker sheet and reads
        // as its label then its value.
        const select = page.getByLabel(label).and(page.locator('select'));
        const field = pickerField(page, label);
        await select.or(field).first().waitFor();
        if (await select.count()) {
            await expect(select.locator('option:checked')).toHaveText(value);
        } else {
            await expect(field).toHaveAccessibleName(`${label} ${value}`);
        }
    },
);

Then(
    'the meal count for {string} is {int}',
    async ({ page }, diet: string, count: number) => {
        const counts = page.locator('[data-meal-counts]');
        await expect(counts).toBeVisible();
        const row = counts.locator('li').filter({ hasText: diet });
        if (count === 0) await expect(row).toHaveCount(0);
        else await expect(row).toHaveAttribute('data-count', String(count));
    },
);

Then(
    'the musician list offers no {string} view',
    async ({ page }, view: string) => {
        // The views are there, so the missing one is a choice, not a delay.
        await expect(
            page
                .getByRole('radio', { name: 'Sections', exact: true })
                .filter({ visible: true }),
        ).toBeVisible();
        await expect(
            page
                .getByRole('radio', { name: view, exact: true })
                .filter({ visible: true }),
        ).toHaveCount(0);
    },
);
