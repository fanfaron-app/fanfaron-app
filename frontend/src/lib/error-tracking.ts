import * as Sentry from '@sentry/sveltekit';
import { apiUrl } from '#lib/api.ts';
import { scrubBreadcrumb, scrubDeep } from '#lib/sentry-scrub.ts';
import { version } from '$app/env';

// Integrations that cost on every navigation or callback, for nothing we read:
// a session request on each route change, and a wrapper around every timer,
// animation frame and event listener. Errors in those still reach the global
// handlers. Tracing is not filtered here: `__SENTRY_TRACING__` in
// vite.config.ts removes it from the bundle.
const UNUSED_INTEGRATIONS = new Set(['BrowserSession', 'BrowserApiErrors']);

// The last project the backend named, so the next launch can start at once.
const REMEMBERED = 'fanfaron.errorTracking';

let started = false;

/** Start reporting errors to the backend's project, once.
 *
 * The DSN and the environment come from the backend's /api/config, so the
 * vault stays their one source and no build carries them. */
function startErrorTracking(dsn: string, environment: string | null): void {
    if (started) {
        return;
    }
    started = true;
    Sentry.init({
        dsn,
        environment: environment ?? undefined,
        // The build id, the one the service worker and /_app/version.json
        // carry: it tells which deployment an error came from.
        release: version,
        // Reports go through the backend. Content blockers drop them on the
        // way to the tracker: EasyPrivacy, on by default in uBlock Origin,
        // blocks every URL with `?sentry_key=`.
        tunnel: apiUrl('/api/client-errors'),
        // The relay forwards the report only, so the session cookie has no
        // reason to travel with it (Sentry docs, "Tunneling").
        transportOptions: { fetchOptions: { credentials: 'omit' } },
        integrations: (defaults) =>
            defaults.filter(({ name }) => !UNUSED_INTEGRATIONS.has(name)),
        // Since v11 an unset value collects everything. Keep what identifies a
        // person out: no user fields, cookies, headers, bodies or query strings.
        dataCollection: {
            userInfo: false,
            cookies: false,
            httpHeaders: false,
            httpBodies: [],
            urlQueryParams: false,
        },
        // What remains can still name someone: an e-mail in an error message,
        // an invitation token in a URL. The backend scrubs the same way.
        beforeSend: (event) => scrubDeep(event),
        beforeBreadcrumb: (breadcrumb) => scrubBreadcrumb(breadcrumb),
    });
}

/** Start with the project the backend named on an earlier launch, if any.
 *
 * Without it, errors raised before /api/config answers would be lost, and so
 * would a whole session started offline. */
export function startRememberedErrorTracking(): void {
    try {
        const remembered = JSON.parse(
            localStorage.getItem(REMEMBERED) ?? 'null',
        );
        if (typeof remembered?.dsn === 'string') {
            startErrorTracking(remembered.dsn, remembered.environment ?? null);
        }
    } catch {
        // Storage blocked or garbled: wait for /api/config.
    }
}

/** Follow the backend's answer: start and remember its project, or forget it.
 *  A project it no longer names stops being used from the next launch. */
export function followErrorTracking(
    dsn: string | null,
    environment: string | null,
): void {
    try {
        if (dsn) {
            localStorage.setItem(
                REMEMBERED,
                JSON.stringify({ dsn, environment }),
            );
        } else {
            localStorage.removeItem(REMEMBERED);
        }
    } catch {
        // Storage blocked: this launch still reports.
    }
    if (dsn) {
        startErrorTracking(dsn, environment);
    }
}
