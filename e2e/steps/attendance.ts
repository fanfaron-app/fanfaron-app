import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    clearEventAnswers,
    createEvent,
    findEventId,
    getFanfareSlug,
    getMusicianIdByName,
    setAttendanceDirectly,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

// The counts these scenarios assert are only meaningful from a known starting
// point, so the event is declared answer-free rather than merely present: an
// earlier scenario of the same file answers it, and a plain "there is an event"
// would hand the next one a roster that has already voted.
/** The event the Background declared, so the answer steps need not name it. */
let attendanceEventId: string | null = null;

Given(
    'there is an unanswered event {string}',
    async ({ workerServers }, name: string) => {
        attendanceEventId =
            findEventId(workerServers.dbPath, fanfareSlug, name) ??
            createEvent(
                workerServers.dbPath,
                fanfareSlug,
                name,
                '2027-09-20T19:00:00Z',
            );
        clearEventAnswers(workerServers.dbPath, attendanceEventId);
    },
);

Given(
    '{string} has answered {string}',
    async ({ workerServers }, musician: string, status: string) => {
        if (!attendanceEventId)
            throw new Error('Declare the event in the Background first');
        setAttendanceDirectly(
            workerServers.dbPath,
            getMusicianIdByName(workerServers.dbPath, musician, fanfareSlug),
            attendanceEventId,
            status,
        );
    },
);

/** A musician's answer in the musician list: the board's round button, or
 *  the disc everyone else reads. */
function answerOf(page: Page, musician: string) {
    const name = new RegExp(`^${musician}'s answer:`);
    return page
        .getByRole('button', { name })
        .or(page.getByRole('img', { name }))
        .filter({ visible: true });
}

/** The menu of what the board does for one musician. */
async function openMenuOf(page: Page, musician: string) {
    await page
        .getByRole('button', { name: `Options for ${musician}`, exact: true })
        .click();
    return page.getByRole('dialog', { name: `${musician}'s answer` });
}

Then("I can change {string}'s answer", async ({ page }, musician: string) => {
    await expect(
        page.getByRole('button', {
            name: new RegExp(`^${musician}'s answer: .*Tap to change\\.$`),
        }),
    ).toBeVisible();
});

// Members read a disc per musician instead of the board's buttons, so wait
// for the list to render before asserting the buttons are absent.
Then("I cannot change anyone's answer", async ({ page }) => {
    await expect(answerOf(page, 'Existing User')).toBeVisible();
    await expect(
        page.getByRole('button', { name: /answer: .*Tap to change\.$/ }),
    ).toHaveCount(0);
    await expect(
        page.getByRole('button', { name: /^Options for / }),
    ).toHaveCount(0);
});

When("I tap {string}'s answer", async ({ page }, musician: string) => {
    const button = answerOf(page, musician);
    const before = await button.getAttribute('data-status');
    await button.click();
    await expect(button).not.toHaveAttribute('data-status', before ?? '');
});

Then(
    "{string}'s answer is {string}",
    async ({ page }, musician: string, status: string) => {
        await expect(answerOf(page, musician)).toHaveAttribute(
            'data-status',
            status,
        );
    },
);

When(
    "I choose {string} in {string}'s menu",
    async ({ page }, entry: string, musician: string) => {
        const menu = await openMenuOf(page, musician);
        await menu.getByRole('button', { name: entry }).click();
        await expect(menu).toHaveCount(0);
    },
);

When(
    "I set {string}'s instrument for this event to {string}",
    async ({ page }, musician: string, instrument: string) => {
        const menu = await openMenuOf(page, musician);
        await menu
            .getByRole('button', { name: /^Instrument for this event/ })
            .click();
        await page
            .getByRole('dialog', { name: 'Instrument for this event' })
            .getByRole('button', { name: new RegExp(`^${instrument}`) })
            .click();
    },
);

Then(
    "{string}'s menu offers no instrument for this event",
    async ({ page }, musician: string) => {
        const menu = await openMenuOf(page, musician);
        await expect(
            menu.getByRole('button', { name: 'Present' }),
        ).toBeVisible();
        await expect(
            menu.getByRole('button', { name: /^Instrument for this event/ }),
        ).toHaveCount(0);
        await page.keyboard.press('Escape');
    },
);

Then(
    '{string} is listed in the {string} section',
    async ({ page }, musician: string, section: string) => {
        const group = page
            .locator('section[data-section]')
            .filter({ has: page.getByRole('heading', { name: section }) });
        await expect(
            group.locator(`[data-musician="${musician}"]`),
        ).toBeVisible();
    },
);

Then(
    '{string} is shown playing {string} at this event only',
    async ({ page }, musician: string, instrument: string) => {
        await expect(
            page
                .locator(`[data-musician="${musician}"]`)
                .locator('[data-plays-here]'),
        ).toHaveText(`Plays ${instrument} at this event only`);
    },
);
