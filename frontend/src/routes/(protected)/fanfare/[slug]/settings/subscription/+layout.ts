import { Capacitor } from '@capacitor/core';
import { redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import { paysHere, subscriptionHref } from '#lib/billing.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import type { LayoutLoad } from './$types';

// Decided before anything shows. Only the board manages the subscription,
// and a demo band is never billed. The iOS app says nothing of it, and the
// Android app only shows where it stands: the forms that lead to a payment
// are for the website.
export const load: LayoutLoad = async ({ params, parent, url }) => {
    const { musician } = await parent();
    const band = get(userFanfares).find((f) => f.slug === params.slug);
    if (
        Capacitor.getPlatform() === 'ios' ||
        !musician?.is_board ||
        band?.is_demo
    ) {
        redirect(302, `/fanfare/${params.slug}/settings`);
    }

    const home = subscriptionHref(params.slug);
    if (!paysHere() && url.pathname !== home) redirect(302, home);
};
