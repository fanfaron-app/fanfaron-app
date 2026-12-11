import { Capacitor } from '@capacitor/core';
import { redirect } from '@sveltejs/kit';
import type { PageLoad } from './$types';

// The native apps say nothing of payment: the app stores forbid leading to a
// payment made elsewhere. Only the website shows the prices.
export const load: PageLoad = () => {
    if (Capacitor.isNativePlatform()) redirect(307, '/');
};
