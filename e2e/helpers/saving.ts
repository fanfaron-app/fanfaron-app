import type { Page } from '@playwright/test';

/**
 * Do `act`, then wait until the app saves: the answer to a PATCH it sends,
 * whose body holds `value` when one is given. The page shows nothing once it
 * has saved, and a reload sooner would race the save.
 */
export async function afterSave(
    page: Page,
    act: () => Promise<void>,
    value?: string,
): Promise<void> {
    const saved = page.waitForResponse((response) => {
        const request = response.request();
        if (request.method() !== 'PATCH') return false;
        return (
            value === undefined || (request.postData() ?? '').includes(value)
        );
    });
    await act();
    await saved;
}
