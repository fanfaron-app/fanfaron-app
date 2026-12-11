import { redirect } from '@sveltejs/kit';
import { subscriptionHref } from '#lib/billing.ts';
import type { PageLoad } from './$types';

// Mollie sends the board member back here. The Android App Links leave this
// path to the browser, where the payment started: under /fanfare/, the app
// would open instead.
export const load: PageLoad = ({ params }) => {
    redirect(302, subscriptionHref(encodeURIComponent(params.slug)));
};
