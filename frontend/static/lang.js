// Sets the page's language before the first paint. The app sets it again once
// it has loaded, but too late: a browser decides whether to offer a
// translation from the language the page first declares. Same order as the
// app (Paraglide's strategy): the language picked on this device, then the
// browser's, then English. lang.test.ts checks the key and the languages
// against Paraglide's runtime.
try {
    const locales = ['de', 'en', 'es', 'fr', 'it', 'nl', 'pt-PT'];
    let locale = null;
    try {
        locale = localStorage.getItem('PARAGLIDE_LOCALE');
    } catch {
        // Storage blocked: the browser's language decides.
    }
    if (!locales.includes(locale)) {
        locale = null;
        for (const tag of navigator.languages || []) {
            const base = tag.split('-')[0];
            if (locales.includes(tag)) locale = tag;
            else if (locales.includes(base)) locale = base;
            if (locale) break;
        }
    }
    document.documentElement.lang = locale || 'en';
    // The web app manifest in the same language, before the browser reads it
    // (src/lib/manifest-link.ts).
    const link = document.querySelector('link[rel="manifest"]');
    const href = link?.getAttribute('href');
    if (href) {
        link.setAttribute(
            'href',
            href.replace(
                /manifest-[\w-]+\.webmanifest$/,
                `manifest-${document.documentElement.lang}.webmanifest`,
            ),
        );
    }
} catch {
    // The page keeps the language it was served with.
}
