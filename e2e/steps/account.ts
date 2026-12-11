import { createBdd } from 'playwright-bdd';
import { test } from '../fixtures';
import { getBandSlugs, seedClosedAccountActivity } from '../helpers/db';
import { signUp } from '../helpers/signup';

const { Given, When } = createBdd(test);

// A throwaway account for the closure happy path: unused by other features, so
// anonymizing it does not disturb the shared worker database.
const DISPOSABLE_EMAIL = 'close-me@example.com';

Given('I am logged in as a new user', async ({ page, workerServers }) => {
    await signUp(page, workerServers, DISPOSABLE_EMAIL, 'Closable User');
});

When('I close my account', async ({ page }) => {
    await page.locator('#close-confirm').fill(DISPOSABLE_EMAIL);
    await page.getByRole('button', { name: 'Close account' }).click();
});

Given(
    'a member who published an announcement has closed their account',
    async ({ workerServers }) => {
        const slugs = getBandSlugs(workerServers.dbPath);
        seedClosedAccountActivity(workerServers.dbPath, slugs.a);
    },
);
