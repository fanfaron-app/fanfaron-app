import { expect, type Page } from '@playwright/test';
import { latestOtpCode } from './db';

/** The code the server sent to `identifier`. It is written before the server
 *  answers the request for it, so it is there once the page has moved on;
 *  polled all the same, so that a slow page cannot read too early. */
export async function sentCode(
    dbPath: string,
    identifier: string,
): Promise<string> {
    let code = '';
    await expect
        .poll(() => {
            code = latestOtpCode(dbPath, identifier);
            return code;
        })
        .toBeTruthy();
    return code;
}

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

    const code = page.getByRole('textbox', { name: /verification code/i });
    await code.fill(await sentCode(servers.dbPath, email));
    await code.press('Enter');

    // A fresh account has no name yet, so it lands on the welcome identity step.
    await page.waitForURL(/\/welcome$/);
    await page.locator('#welcome-name').fill(name);
    await page.locator('#welcome-name').press('Enter');
    await page.waitForURL((url) => !url.pathname.includes('/welcome'));
}
