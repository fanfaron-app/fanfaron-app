import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { test } from '../fixtures';
import { getFanfareSlug } from '../helpers/db';

const { Given } = createBdd(test);

const fanfareSlug = getFanfareSlug();

Given('the band has no room left for files', async ({ workerServers }) => {
    // A quota of one byte: any file takes the band past it.
    const db = new Database(workerServers.dbPath);
    db.prepare('UPDATE fanfare SET storage_quota = 1 WHERE slug = ?').run(
        fanfareSlug,
    );
    db.close();
});
