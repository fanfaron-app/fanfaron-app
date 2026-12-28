/**
 * The clock of the e2e suite. Every run starts at the same moment, E2E_EPOCH,
 * whatever the real date: the servers through libfaketime (faketime.sh), the
 * pages through Playwright's clock, the steps through `testNow()`. A date written
 * in a feature stays valid as long as it comes after E2E_EPOCH.
 *
 * The runner itself stays on real time. Playwright's clock compares the
 * runner's time with the browser's at every page load, and the browser runs on
 * real time: a faked runner would set the page back to the time of its first
 * load on each reload.
 */

import path from 'node:path';
import { fileURLToPath } from 'node:url';

/** Runs a command on the suite's clock: `faketime.sh <serverClock()> cmd…`. */
export const FAKETIME_SH = path.resolve(
    path.dirname(fileURLToPath(import.meta.url)),
    '../faketime.sh',
);

/** When every run starts, in UTC. The seed runs an hour earlier: keep
 *  `db-reset-e2e` in the justfile and the CI seed step in step. */
export const E2E_EPOCH = Date.UTC(2027, 2, 1, 10);

/** When this run started, in real time. playwright.config.ts sets it once and
 *  the workers inherit it. */
function runStart(): number {
    const value = Number(process.env.E2E_RUN_START);
    if (!value) {
        throw new Error(
            'E2E_RUN_START is unset: run the suite with Playwright',
        );
    }

    return value;
}

/** The time of the suite now, in milliseconds. */
export function testNowMs(): number {
    return E2E_EPOCH + Date.now() - runStart();
}

/** The time of the suite now. */
export function testNow(): Date {
    return new Date(testNowMs());
}

/** The FAKETIME value that puts a server on the time of the suite. */
export function serverClock(): string {
    const offset = Math.round((E2E_EPOCH - runStart()) / 1000);
    return offset >= 0 ? `+${offset}` : `${offset}`;
}
