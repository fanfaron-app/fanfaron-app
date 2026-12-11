import type { Locale } from '#lib/paraglide/runtime.js';

/**
 * The file name of a web app manifest, at the end of the link's address.
 * static/lang.js repeats it: it runs before the app and cannot import it.
 */
export const MANIFEST_FILE = /manifest-[\w-]+\.webmanifest$/;

/**
 * Link the web app manifest in this language, which a browser shows in its
 * install dialog. The browser reads the manifest again when the link changes.
 */
export function linkManifest(locale: Locale) {
    const link = document.querySelector('link[rel="manifest"]');
    const href = link?.getAttribute('href');
    if (!link || !href) return;
    const localized = href.replace(
        MANIFEST_FILE,
        `manifest-${locale}.webmanifest`,
    );
    if (localized !== href) link.setAttribute('href', localized);
}
