import { redirect } from '@sveltejs/kit';
import { subscriptionHref } from '#lib/billing.ts';
import type { PageLoad } from './$types';

// The billing e-mails and text messages link here. The Android App Links
// leave this path to the browser, where the board can pay: under /fanfare/,
// the app would open instead, and it says nothing of payment.
export const load: PageLoad = ({ params }) => {
    redirect(302, subscriptionHref(encodeURIComponent(params.slug)));
};
