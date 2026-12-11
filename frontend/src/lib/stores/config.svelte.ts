import { apiFetch } from '#lib/api.ts';
import { followErrorTracking } from '#lib/error-tracking.ts';

// Public runtime config the SPA reads once at startup. Defaults keep SMS login
// available so email+phone still work if the request fails. The default phone
// country is the region the server reads a number without a country code in:
// the app reads, checks, formats and gives examples of numbers in it too, so
// both agree. FR mirrors the backend default. Error tracking stays off until
// the backend names its project. Billing stays hidden until the backend says
// bands pay.
export const configState = $state({
    smsEnabled: true,
    defaultPhoneCountry: 'FR',
    sentryDsn: null as string | null,
    sentryEnvironment: null as string | null,
    billingLaunched: false,
});

let loaded = false;
// The request in flight: the app and a page asking at the same time share it.
let pending: Promise<void> | null = null;

/** Fetch the public config once and cache it. Safe to call from every page. */
export function loadConfig(): Promise<void> {
    if (loaded) return Promise.resolve();
    pending ??= fetchConfig().finally(() => {
        pending = null;
    });
    return pending;
}

/** Read the public config into the store. A failure leaves the defaults. */
async function fetchConfig(): Promise<void> {
    try {
        const response = await apiFetch('/api/config');
        if (response.ok) {
            const data = await response.json();
            configState.smsEnabled = data.sms_enabled ?? true;
            configState.defaultPhoneCountry =
                data.default_phone_country ?? 'FR';
            configState.sentryDsn = data.sentry_dsn ?? null;
            configState.sentryEnvironment = data.sentry_environment ?? null;
            configState.billingLaunched = data.billing_launched ?? false;
            loaded = true;
            followErrorTracking(
                configState.sentryDsn,
                configState.sentryEnvironment,
            );
        }
    } catch {
        // Ignore: defaults stand.
    }
}
