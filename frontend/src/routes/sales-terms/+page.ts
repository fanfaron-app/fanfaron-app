import { Capacitor } from '@capacitor/core';
import { redirect } from '@sveltejs/kit';
import type { PageLoad } from './$types';

// The native apps say nothing of payment, as for the pricing page.
export const load: PageLoad = () => {
    if (Capacitor.isNativePlatform()) redirect(307, '/');
};
