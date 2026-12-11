import { baseLocale } from '#lib/paraglide/runtime.js';
import { manifestResponse } from '#lib/web-manifest.ts';
import type { RequestHandler } from './$types';

// The address of the manifest before there was one per language. An app
// installed then may still read it to check for updates: it gets the English
// one, with the same `id`, rather than the HTML of the app.
export const prerender = true;

/** The manifest in the base language. */
export const GET: RequestHandler = () => manifestResponse(baseLocale);
