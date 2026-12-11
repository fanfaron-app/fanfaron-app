import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    getFanfareSlug,
    seedMemberPiece,
    setPieceDuration,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

/** Seconds from "m:ss". */
function seconds(duration: string): number {
    const [minutes, rest] = duration.split(':');
    return Number(minutes) * 60 + Number(rest);
}

/** A pattern for a text as written in the spec. The page keeps a number and
 *  its unit together with a no-break space, which `\s` matches too. */
function pattern(text: string): string {
    return text
        .split(' ')
        .map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
        .join('\\s+');
}

Given(
    'the piece {string} lasts {string}',
    async ({ workerServers }, title: string, duration: string) => {
        seedMemberPiece(workerServers.dbPath, fanfareSlug, title);
        setPieceDuration(
            workerServers.dbPath,
            fanfareSlug,
            title,
            seconds(duration),
        );
    },
);

Given(
    'the piece {string} has no duration',
    async ({ workerServers }, title: string) => {
        seedMemberPiece(workerServers.dbPath, fanfareSlug, title);
        setPieceDuration(workerServers.dbPath, fanfareSlug, title, null);
    },
);

When('I clear {string}', async ({ page }, label: string) => {
    await page.getByLabel(label).clear();
});

// The duration leads the line under the piece's title.
Then('the piece lasts {string}', async ({ page }, duration: string) => {
    await expect(
        page
            .getByText(new RegExp(`^${pattern(duration)} · `))
            .filter({ visible: true })
            .first(),
    ).toBeVisible();
});

Then('the piece shows no duration', async ({ page }) => {
    const line = page
        .getByText(/^(Added on|Arranged by) /)
        .filter({ visible: true });
    await expect(line.first()).toBeVisible();
    await expect(
        page.getByText(/^\d+:\d{2} · /).filter({ visible: true }),
    ).toHaveCount(0);
});

// The line under the setlist's name: its tune count, then its length.
Then('the setlist lasts {string}', async ({ page }, duration: string) => {
    await expect(
        page
            .getByText(new RegExp(`tunes? · ${pattern(duration)}( ·|$)`))
            .filter({ visible: true })
            .first(),
    ).toBeVisible();
});

Then(
    'the setlist says {int} tune has no duration',
    async ({ page }, count: number) => {
        await expect(
            page
                .getByText(`${count} with no duration`)
                .filter({ visible: true })
                .first(),
        ).toBeVisible();
    },
);

Then('the setlist shows no duration', async ({ page }) => {
    await expect(
        page
            .getByText(/^\d+ tunes?$/)
            .filter({ visible: true })
            .first(),
    ).toBeVisible();
    await expect(
        page.getByText(/ · \d+:\d{2}|with no duration|–:––/),
    ).toHaveCount(0);
});

Then(
    'the tune {string} shows {string}',
    async ({ page }, title: string, duration: string) => {
        await expect(
            page
                .locator('a[href*="setlist="]')
                .filter({ hasText: title, visible: true })
                .first(),
        ).toContainText(duration);
    },
);

Then(
    'the setlist row {string} shows {string}',
    async ({ page }, name: string, text: string) => {
        await expect(
            page
                .locator('a[href*="/partitions/setlists/"]')
                .filter({ hasText: name, visible: true })
                .first(),
        ).toContainText(new RegExp(pattern(text)));
    },
);

Then(
    'the setlist {string} shows {int} tunes lasting {string}',
    async ({ page }, name: string, count: number, duration: string) => {
        await expect(
            page.getByRole('link', { name }).filter({ visible: true }).first(),
        ).toContainText(new RegExp(`${count} tunes · ${pattern(duration)}`));
    },
);
