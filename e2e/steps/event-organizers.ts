import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    addEventOrganizer,
    createEvent,
    findEventId,
    getFanfareSlug,
    getMusicianIdByName,
} from '../helpers/db';

const { Given, Then, When } = createBdd(test);

const fanfareSlug = getFanfareSlug();

// Creating an event through the form pre-selects its author as organizer, so a
// scenario that removes an organizer needs one to start with — an event conjured
// straight into the database has none, and the chip to click never appears.
Given(
    'there is an event {string} that I organize',
    async ({ workerServers }, name: string) => {
        const eventId =
            findEventId(workerServers.dbPath, fanfareSlug, name) ??
            createEvent(
                workerServers.dbPath,
                fanfareSlug,
                name,
                '2027-08-01T20:00:00Z',
            );
        addEventOrganizer(
            workerServers.dbPath,
            eventId,
            getMusicianIdByName(
                workerServers.dbPath,
                'Existing User',
                fanfareSlug,
            ),
        );
    },
);

// The event is conjured straight into the database, then handed to the plain
// member: creating it through the form would pre-select its board author as
// organizer, which is the opposite of what these scenarios need.
Given(
    'there is an event {string} that a plain member organizes',
    async ({ workerServers }, name: string) => {
        const eventId =
            findEventId(workerServers.dbPath, fanfareSlug, name) ??
            createEvent(
                workerServers.dbPath,
                fanfareSlug,
                name,
                '2027-08-01T20:00:00Z',
            );
        addEventOrganizer(
            workerServers.dbPath,
            eventId,
            getMusicianIdByName(
                workerServers.dbPath,
                'Regular Member',
                fanfareSlug,
            ),
        );
    },
);

Given(
    'there is an event {string} that {string} organizes',
    async ({ workerServers }, name: string, organizer: string) => {
        const eventId =
            findEventId(workerServers.dbPath, fanfareSlug, name) ??
            createEvent(
                workerServers.dbPath,
                fanfareSlug,
                name,
                '2027-08-01T20:00:00Z',
            );
        addEventOrganizer(
            workerServers.dbPath,
            eventId,
            getMusicianIdByName(workerServers.dbPath, organizer, fanfareSlug),
        );
    },
);

// The field shows once the roster has loaded, read-only for a member who is
// not on the board. Wait for its label first: before the roster, there is no
// Add button whatever the rule, and the absence would prove nothing. The
// button reads "Add" then the field's label.
Then('I do not see the organizers picker', async ({ page }) => {
    await expect(page.getByText('Organizers', { exact: true })).toBeVisible();
    await expect(
        page.getByRole('button', { name: 'Add Organizers' }),
    ).toHaveCount(0);
});

Then('my name is selected in the organizers list', async ({ page }) => {
    const badge = page.getByRole('button', {
        name: 'Existing User, Remove',
    });
    await expect(badge).toBeVisible();
});

Then('I see the organizer {string}', async ({ page }, name: string) => {
    const organizers = page
        .locator('[data-organizers]')
        .filter({ visible: true });
    await expect(organizers.getByText(name, { exact: true })).toBeVisible();
});

// The organizers come with the event: once its name shows, a missing one is
// missing and not late.
Then(
    'the event {string} is not organized by {string}',
    async ({ page }, event: string, name: string) => {
        await expect(
            page.getByRole('heading', { level: 1, name: event }),
        ).toBeVisible();
        const organizers = page
            .locator('[data-organizers]')
            .filter({ visible: true });
        await expect(organizers.getByText(name, { exact: true })).toHaveCount(
            0,
        );
    },
);

Then(
    'the organizers are labelled {string}',
    async ({ page }, label: string) => {
        const organizers = page
            .locator('[data-organizers]')
            .filter({ visible: true });
        await expect(
            organizers.getByText(label, { exact: true }),
        ).toBeVisible();
    },
);

When('I remove my name from the organizers list', async ({ page }) => {
    const badge = page.getByRole('button', {
        name: 'Existing User, Remove',
    });
    await badge.click();
});
