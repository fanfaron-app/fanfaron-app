import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { EXPANDED, MEDIUM } from '../../frontend/src/lib/breakpoints';
import { expect, test } from '../fixtures';
import { bandSlugByLetter, getFanfareName } from '../helpers/db';

const { Given, When, Then } = createBdd(test);

// Imported rather than restated so a threshold cannot drift between the app and
// the spec that checks it. One pixel inside each class is enough — the boundary
// itself is covered by the unit test on the tokens.
const WIDTHS: Record<string, number> = {
    compact: MEDIUM - 120,
    medium: MEDIUM + 100,
    expanded: EXPANDED + 260,
};

Given('the window is {word}', async ({ page }, size: string) => {
    const width = WIDTHS[size];
    if (!width) {
        throw new Error(
            `Unknown window size class "${size}" (expected ${Object.keys(WIDTHS).join(', ')})`,
        );
    }
    await page.setViewportSize({ width, height: 900 });
});

Then('I see the bottom navigation bar', async ({ page }) => {
    await expect(page.locator('[data-nav="bar"]')).toBeVisible();
});

Then('I do not see the bottom navigation bar', async ({ page }) => {
    await expect(page.locator('[data-nav="bar"]')).toBeHidden();
});

Then('I see the navigation rail', async ({ page }) => {
    await expect(page.locator('[data-nav="rail"]')).toBeVisible();
});

Then('I do not see the navigation rail', async ({ page }) => {
    await expect(page.locator('[data-nav="rail"]')).toBeHidden();
});

Then('a single pane fills the content area', async ({ page }) => {
    // The shell only becomes a grid once both panes are on screen, so its own
    // display tells the two states apart without measuring anything.
    await expect(page.locator('.list-detail-shell')).toHaveCSS(
        'display',
        'block',
    );
});

Then('the list and the detail sit side by side', async ({ page }) => {
    await expect(page.locator('.list-detail-shell')).toHaveCSS(
        'display',
        'grid',
    );
    await expect(page.locator('[data-detail-pane]')).toBeVisible();
});

Then('there is no back arrow', async ({ page }) => {
    await expect(
        page.locator('[aria-label="Back"]').filter({ visible: true }),
    ).toHaveCount(0);
});

When('I click the back arrow', async ({ page }) => {
    // A page in the detail pane may carry a second back arrow, to the same
    // place: click the first one shown.
    await page
        .locator('[aria-label="Back"]')
        .filter({ visible: true })
        .first()
        .click();
});

Then(
    'the list offers the {string} action exactly once',
    async ({ page }, label: string) => {
        // The create button of the empty detail pane has a text label, not
        // an aria-label: it is not counted here.
        const visible = page.locator(`[aria-label="${label}"]:visible`);
        await expect(visible).toHaveCount(1);
    },
);

/** The name of band A or B in this worker's database. */
function bandName(dbPath: string, letter: string): string {
    return getFanfareName(dbPath, bandSlugByLetter(dbPath, letter));
}

Then(
    'the bottom bar shows band {word}',
    async ({ page, workerServers }, letter: string) => {
        const name = bandName(workerServers.dbPath, letter);
        await expect(
            page
                .locator('[data-nav="bar"]')
                .getByRole('button', { name: `Bands, ${name}`, exact: true }),
        ).toBeVisible();
    },
);

/** Pick a scope in the band sheet of the bottom bar. */
async function switchFromBottomBar(page: Page, name: string): Promise<void> {
    await page
        .locator('[data-nav="bar"]')
        .getByRole('button', { name: /^Bands,/ })
        .click();
    await page
        .getByRole('dialog', { name: 'Switch band' })
        .getByRole('link', { name, exact: true })
        .click();
}

When(
    'I switch to band {word} from the bottom bar',
    async ({ page, workerServers }, letter: string) => {
        await switchFromBottomBar(page, bandName(workerServers.dbPath, letter));
    },
);

When('I switch to all my bands from the bottom bar', async ({ page }) => {
    await switchFromBottomBar(page, 'All my bands');
});

Then(
    'I am on the sheet music page of band {word}',
    async ({ page, workerServers }, letter: string) => {
        const slug = bandSlugByLetter(workerServers.dbPath, letter);
        await expect(page).toHaveURL(
            new RegExp(`/fanfare/${slug}/partitions(\\?|$)`),
        );
    },
);

Then(
    'I am on the events page of band {word}',
    async ({ page, workerServers }, letter: string) => {
        const slug = bandSlugByLetter(workerServers.dbPath, letter);
        await expect(page).toHaveURL(
            new RegExp(`/fanfare/${slug}/events(\\?|$)`),
        );
    },
);

Then(
    'the header shows the name of band {word}',
    async ({ page, workerServers }, letter: string) => {
        await expect(
            page
                .locator('header')
                .filter({ visible: true })
                .getByText(bandName(workerServers.dbPath, letter)),
        ).toBeVisible();
    },
);
