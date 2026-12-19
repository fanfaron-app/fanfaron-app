import { redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import { paysHere } from '#lib/billing.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import type { LayoutLoad } from './$types';

// Decided before anything shows. Only the board manages the subscription,
// and a demo band is never billed. The native apps say nothing of it: the
// app stores forbid it, so the subscription is for the website.
export const load: LayoutLoad = async ({ params, parent }) => {
    const { musician } = await parent();
    const band = get(userFanfares).find((f) => f.slug === params.slug);
    if (!paysHere() || !musician?.is_board || band?.is_demo) {
        redirect(302, `/fanfare/${params.slug}/settings`);
    }
};
