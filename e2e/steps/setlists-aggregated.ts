import type { Locator, Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    addSetlistTune,
    bandSlugByLetter,
    createSetlist,
    seedMemberPiece,
    seedSheetMusic,
} from '../helpers/db';
import { openSheet } from '../helpers/picker';

const { Given, When, Then } = createBdd(test);

/** Setlist rows of the aggregated directory, tagged with their band. */
function setlistRows(page: Page): Locator {
    return page.locator('a[href*="/partitions/setlists/"]');
}

/** Tune links of the reading pane, which carry the setlist in their query. */
function tuneLinks(page: Page): Locator {
    return page.locator('a[href*="setlist="]');
}

// Declared, not assumed: the comment here used to claim the setlists steps
// cleaned up before each scenario, which is true of the single-band feature and
// was never true of this one — so the Background stacked a fresh "Street Parade"
// on every scenario and opening it by name became a lottery.
Given(
    'there is a setlist {string} with tunes {string} in band {word}',
    async ({ workerServers }, name: string, tunes: string, band: string) => {
        const slug = bandSlugByLetter(workerServers.dbPath, band);
        // "Caravan" comes from the shared library seed; the others are added as
        // member-authored pieces, like the mono setlists feature does.
        seedSheetMusic(workerServers.dbPath, slug);
        const titles = tunes.split(',').map((t) => t.trim());
        for (const title of titles) {
            if (title !== 'Caravan')
                seedMemberPiece(workerServers.dbPath, slug, title);
        }
        const setlistId = createSetlist(workerServers.dbPath, slug, name);
        for (const title of titles) {
            addSetlistTune(workerServers.dbPath, slug, setlistId, title);
        }
    },
);

Given(
    'there is a setlist {string} in band {word}',
    async ({ workerServers }, name: string, band: string) => {
        createSetlist(
            workerServers.dbPath,
            bandSlugByLetter(workerServers.dbPath, band),
            name,
        );
    },
);

Given('I navigate to the all-bands sheet music page', async ({ page }) => {
    await page.goto('/fanfare/all/partitions');
});

Then(
    'I see the setlist row {string} from {string}',
    async ({ page }, name: string, band: string) => {
        await expect(
            setlistRows(page)
                .filter({ hasText: `${name} · ${band}` })
                .first(),
        ).toBeVisible();
    },
);

When('I open the setlist row {string}', async ({ page }, name: string) => {
    await setlistRows(page).filter({ hasText: name }).first().click();
    // On desktop the setlist immediately preselects its first tune, so the URL
    // moves on; the master header naming the setlist is the stable landmark.
    await expect(
        page.getByRole('heading', { name, level: 1 }).first(),
    ).toBeVisible();
});

When('I play the setlist row {string}', async ({ page }, name: string) => {
    await page
        .getByRole('link', { name: `Play ${name}`, exact: true })
        .filter({ visible: true })
        .first()
        .click();
    await expect(page).toHaveURL(/setlist=/);
});

Then('the reading links stay within the all-bands scope', async ({ page }) => {
    const hrefs = await tuneLinks(page).evaluateAll((links) =>
        links.map((link) => link.getAttribute('href') ?? ''),
    );
    expect(hrefs.length).toBeGreaterThan(0);
    for (const href of hrefs) {
        expect(href).toContain('/fanfare/all/partitions/');
    }
});

When('I start creating a setlist', async ({ page }) => {
    await page
        .getByRole('button', { name: 'New setlist' })
        .filter({ visible: true })
        .first()
        .click();
});

/** The band picker has one button per eligible band, each labelled with the
 *  band's avatar initial before its name. It is a sheet on a phone and a menu
 *  under its button on a wide window. */
function bandChoice(page: Page, band: string): Locator {
    return openSheet(page).getByRole('button', { name: band });
}

Then('I can pick the band {string}', async ({ page }, band: string) => {
    await expect(bandChoice(page, band)).toBeVisible();
});

Then('I cannot pick the band {string}', async ({ page }, band: string) => {
    await expect(bandChoice(page, band)).toHaveCount(0);
});
