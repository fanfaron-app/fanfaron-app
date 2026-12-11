import * as m from '#lib/paraglide/messages.js';
import type { Locale } from '#lib/paraglide/runtime.js';

// The web app manifest, one per language (see the routes that serve it).
// Only the description and the screenshots change from one language to the
// next. The `id` stays the same, so that a browser sees one app in all
// languages. The `name` stays the same too: Chrome asks the user to review an
// installed app whose name changes.

// The first four screens of the home page. Chrome shows eight screenshots at
// most, counted in the order of the file, phone and computer together.
const SCREENS = [
    { file: '1-feed', title: m.home_feedTitle },
    { file: '2-event', title: m.home_eventTitle },
    { file: '3-reader', title: m.home_readerTitle },
    { file: '4-setlist', title: m.home_setlistTitle },
];

// `narrow` shows on a phone, `wide` on a computer. Chrome wants the same
// aspect ratio for all the screenshots of one form factor, and JPEG or PNG.
const DEVICES = [
    { kind: 'phone', sizes: '540x960', form_factor: 'narrow' },
    { kind: 'laptop', sizes: '1280x800', form_factor: 'wide' },
] as const;

/** The manifest in one language. */
export function webManifest(locale: Locale) {
    return {
        id: '/',
        name: 'fanfaron.app',
        short_name: 'Fanfaron',
        description: m.about_description({}, { locale }),
        lang: locale,
        start_url: '/',
        scope: '/',
        display: 'standalone',
        theme_color: '#1B2440',
        background_color: '#1B2440',
        icons: [
            {
                src: '/icon-192.png',
                sizes: '192x192',
                type: 'image/png',
                purpose: 'any',
            },
            {
                src: '/icon-512.png',
                sizes: '512x512',
                type: 'image/png',
                purpose: 'any',
            },
            {
                src: '/icon-512-maskable.png',
                sizes: '512x512',
                type: 'image/png',
                purpose: 'maskable',
            },
        ],
        screenshots: DEVICES.flatMap((device) =>
            SCREENS.map((screen) => ({
                src: `/screenshots/${locale}/${device.kind}/${screen.file}.jpg`,
                sizes: device.sizes,
                type: 'image/jpeg',
                form_factor: device.form_factor,
                label: m.home_screenshotAlt(
                    { screen: screen.title({}, { locale }) },
                    { locale },
                ),
            })),
        ),
    };
}

/** The manifest as an HTTP response, with the type the HTML spec asks for. */
export function manifestResponse(locale: Locale): Response {
    return new Response(JSON.stringify(webManifest(locale), null, 4), {
        headers: { 'content-type': 'application/manifest+json' },
    });
}
