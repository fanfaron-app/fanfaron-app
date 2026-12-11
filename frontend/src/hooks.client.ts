import * as Sentry from '@sentry/sveltekit';
import type { HandleClientError } from '@sveltejs/kit/hooks';
import { markEnvironment } from '#lib/environment.ts';
import { startRememberedErrorTracking } from '#lib/error-tracking.ts';
import {
    rememberLoadedFiles,
    repairAfterModuleError,
} from '#lib/stale-modules.ts';
import { loadConfig } from '#lib/stores/config.svelte.ts';

markEnvironment();
rememberLoadedFiles();

// Error tracking reports to the project the backend names in /api/config: at
// once with the one it named last time, else as soon as it answers. A backend
// without a DSN, in dev, leaves it off.
startRememberedErrorTracking();
void loadConfig();

// A build file that fails to load is fetched again, and the page reloads,
// before the error page shows.
const logError: HandleClientError = async ({ error }) => {
    console.error(error);
    await repairAfterModuleError(error);
};

// Reports nothing until error tracking has started.
export const handleError = Sentry.handleErrorWithSentry(logError);
