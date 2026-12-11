import type { Page } from '@playwright/test';
import { latestOtpCode } from './db';

/** Sign up a new account through the login screen, and give it a name. */
export async function signUp(
    page: Page,
    servers: { baseURL: string; dbPath: string },
    email: string,
    name: string,
): Promise<void> {
    await page.context().clearCookies();
    await page.goto(servers.baseURL);

    const login = page.getByRole('textbox', {
        name: 'Email address',
        exact: true,
    });
    await login.fill(email);
    await login.press('Enter');
    await page.waitForURL(/\/verify$/);

    await page.waitForTimeout(1000);
    const code = page.getByRole('textbox', { name: /verification code/i });
    await code.fill(latestOtpCode(servers.dbPath, email));
    await code.press('Enter');

    // A fresh account has no name yet, so it lands on the welcome identity step.
    await page.waitForURL(/\/welcome$/);
    await page.locator('#welcome-name').fill(name);
    await page.locator('#welcome-name').press('Enter');
    await page.waitForURL((url) => !url.pathname.includes('/welcome'));
}
