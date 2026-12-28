import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { sentCode } from '../helpers/signup';

const { Given, When, Then } = createBdd(test);

Given('SMS login is turned off', async ({ page }) => {
    await page.route('**/api/config', async (route) => {
        const response = await route.fetch();
        const config = await response.json();
        await route.fulfill({
            response,
            json: { ...config, sms_enabled: false },
        });
    });
});

Given('I am on the login page', async ({ page, workerServers }) => {
    await page.context().clearCookies();
    await page.goto(workerServers.baseURL);
});

When(
    'I enter the OTP code for {string}',
    async ({ page, workerServers }, email: string) => {
        // The field shows once the server has answered the request for a
        // code: an older code of the same address cannot be read instead.
        const field = page.getByRole('textbox', { name: /verification code/i });
        await expect(field).toBeVisible();
        await field.fill(await sentCode(workerServers.dbPath, email));
    },
);

When('I enter an invalid OTP code', async ({ page }) => {
    await page
        .getByRole('textbox', { name: /verification code/i })
        .fill('999999');
});

When('I come back to the login page later', async ({ page, workerServers }) => {
    // A new visit: nothing is left of the login just made but what the
    // device keeps.
    await page.evaluate(() => sessionStorage.clear());
    await page.context().clearCookies();
    await page.goto(workerServers.baseURL);
});

Then('the login asks for a phone number', async ({ page }) => {
    await expect(
        page.getByLabel('Phone number', { exact: true }),
    ).toHaveAttribute('type', 'tel');
});

Then('the login asks for an email address', async ({ page }) => {
    await expect(
        page.getByLabel('Email address', { exact: true }),
    ).toHaveAttribute('type', 'email');
});

Then("I see the app's logo once", async ({ page }) => {
    await expect(
        page.locator('img[src="/icon.svg"]').filter({ visible: true }),
    ).toHaveCount(1);
});
