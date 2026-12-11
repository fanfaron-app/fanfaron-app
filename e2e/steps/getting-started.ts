import type { Locator, Page } from '@playwright/test';
import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    addBandMember,
    createEvent,
    daysFromNow,
    hexId,
    insertBand,
    seedAnnouncement,
    seedPartlessPiece,
    setBoard,
    setFeature,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

/** The accounts of the default fixture and of the @member scenarios. */
const BOARD_EMAIL = 'existing@example.com';
const MEMBER_EMAIL = 'member@example.com';

// The new band of the scenario. Shared across its steps (workers run
// scenarios one at a time).
let newBand = '';

/** Found a band that shows the getting started card, with the default
 *  account on its board. Returns its slug. */
function foundNewBand(dbPath: string): string {
    const slug = `new-band-${hexId().slice(0, 8)}`;
    const db = new Database(dbPath);
    try {
        const id = insertBand(db, 'Brand New Band', slug);
        db.prepare(
            'UPDATE fanfare SET shows_getting_started = 1 WHERE id = ?',
        ).run(id);
    } finally {
        db.close();
    }
    addBandMember(dbPath, BOARD_EMAIL, slug);
    setBoard(dbPath, BOARD_EMAIL, slug, true);
    return slug;
}

/** The getting started card. */
function card(page: Page): Locator {
    return page.getByRole('region', { name: 'Get started' });
}

/** A step of the card, by its title. */
function step(page: Page, title: string): Locator {
    return card(page).getByRole('link', { name: new RegExp(`^${title}`) });
}

Given(
    'I am logged in as the board member of a new band',
    async ({ workerServers }) => {
        newBand = foundNewBand(workerServers.dbPath);
    },
);

Given('I am logged in as a member of a new band', async ({ workerServers }) => {
    // The @member tag signs the scenario in as the member.
    newBand = foundNewBand(workerServers.dbPath);
    addBandMember(workerServers.dbPath, MEMBER_EMAIL, newBand);
});

Given(
    'the {string} section is off in my new band',
    async ({ workerServers }, label: string) => {
        setFeature(workerServers.dbPath, newBand, label, false);
    },
);

Given(
    'my new band has an event {string}',
    async ({ workerServers }, name: string) => {
        createEvent(workerServers.dbPath, newBand, name, daysFromNow(3));
    },
);

Given(
    'every getting started step is done in my new band',
    async ({ workerServers }) => {
        const db = workerServers.dbPath;
        addBandMember(db, MEMBER_EMAIL, newBand);
        createEvent(db, newBand, 'First rehearsal', daysFromNow(3));
        seedPartlessPiece(db, newBand, 'First tune');
        seedAnnouncement(db, newBand, BOARD_EMAIL, 'Welcome');
    },
);

When('I open the activity page of my new band', async ({ page }) => {
    await page.goto(`/fanfare/${newBand}/activity`);
});

When('I go back to the activity page', async ({ page }) => {
    // Through the app, not a reload: the card must catch up on its own.
    await page
        .getByRole('navigation', { name: 'Navigation' })
        .filter({ visible: true })
        .first()
        .getByRole('link', { name: 'Activity' })
        .click();
    await expect(page).toHaveURL(/\/activity$/);
});

Then('I see the steps {string}', async ({ page }, list: string) => {
    for (const title of list.split(', ')) {
        await expect(step(page, title)).toBeVisible();
    }
});

Then('I do not see the step {string}', async ({ page }, title: string) => {
    await expect(card(page)).toBeVisible();
    await expect(step(page, title)).toHaveCount(0);
});

When('I click the step {string}', async ({ page }, title: string) => {
    await step(page, title).click();
});

Then('the step {string} is done', async ({ page }, title: string) => {
    await expect(
        card(page).getByRole('link', { name: `${title} (Done)` }),
    ).toBeVisible();
});

When('I close the getting started card', async ({ page }) => {
    await card(page)
        .getByRole('button', { name: 'Close the getting started card' })
        .click();
    await expect(card(page)).toHaveCount(0);
});

/** The app's main navigation, whichever of its layouts is on screen. */
function navigation(page: Page): Locator {
    return page
        .getByRole('navigation', { name: 'Navigation' })
        .filter({ visible: true })
        .first();
}

When('I open {string} from the navigation', async ({ page }, name: string) => {
    await navigation(page)
        .getByRole('link', { name: new RegExp(`^${name}`) })
        .click();
});

Then(
    'the navigation leads to the getting started page of my new band',
    async ({ page }) => {
        await expect(
            navigation(page).getByRole('link', { name: /^Get started/ }),
        ).toHaveAttribute('href', `/fanfare/${newBand}/getting-started`);
    },
);
