import { error } from '@sveltejs/kit';
import { isLocale, locales } from '#lib/paraglide/runtime.js';
import { manifestResponse } from '#lib/web-manifest.ts';
import type { EntryGenerator, RequestHandler } from './$types';

// One web app manifest per language, written at build time. A manifest cannot
// translate its screenshots, so the spec suggests one file per language and a
// page that links the right one (Web App Manifest, appendix F). static/lang.js
// and the root layout set the link.
export const prerender = true;

/** The seven files to build, one per language. */
export const entries: EntryGenerator = () =>
    locales.map((locale) => ({ locale }));

/** The manifest of the language in the address. */
export const GET: RequestHandler = ({ params }) => {
    if (!isLocale(params.locale)) error(404);
    return manifestResponse(params.locale);
};
