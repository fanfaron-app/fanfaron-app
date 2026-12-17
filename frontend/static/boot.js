// Runs in the head of app.html, before the first paint. One file rather than
// one per task: Chrome looks ahead of a blocking script only in a page with
// no CSP meta tag, and SvelteKit writes one. Each file would then wait for
// the one before it, a round trip each. It stays in ES5, so that the browser
// check at the end still runs in the old browsers it is there for.

// The theme chosen on this device, so a forced theme never flashes the system
// one. Same key and values as src/lib/theme.ts, which theme.test.ts checks.
(function () {
    var mode = null;
    try {
        mode = localStorage.getItem('theme-mode');
    } catch (error) {
        // Storage blocked: the system theme applies.
    }
    if (mode === 'light' || mode === 'dark') {
        document.documentElement.setAttribute('data-mode', mode);
    }
})();

// The page's language. The app sets it again once it has loaded, but too
// late: a browser decides whether to offer a translation from the language
// the page first declares. Same order as the app (Paraglide's strategy): the
// language picked on this device, then the browser's, then English.
// lang.test.ts checks the key and the languages against Paraglide's runtime.
(function () {
    var locales = ['de', 'en', 'es', 'fr', 'it', 'nl', 'pt-PT'];
    var locale = null;
    var tags;
    var base;
    var link;
    var href;
    var i;
    try {
        locale = localStorage.getItem('PARAGLIDE_LOCALE');
    } catch (error) {
        // Storage blocked: the browser's language decides.
    }
    try {
        if (locales.indexOf(locale) === -1) {
            locale = null;
            tags = navigator.languages || [];
            for (i = 0; i < tags.length && !locale; i++) {
                base = String(tags[i]).split('-')[0];
                if (locales.indexOf(tags[i]) !== -1) locale = tags[i];
                else if (locales.indexOf(base) !== -1) locale = base;
            }
        }
        document.documentElement.lang = locale || 'en';
        // The web app manifest in the same language, before the browser reads
        // it (src/lib/manifest-link.ts).
        link = document.querySelector('link[rel="manifest"]');
        href = link && link.getAttribute('href');
        if (href) {
            link.setAttribute(
                'href',
                href.replace(
                    /manifest-[\w-]+\.webmanifest$/,
                    'manifest-' +
                        document.documentElement.lang +
                        '.webmanifest',
                ),
            );
        }
    } catch (error) {
        // The page keeps the language it was served with. The browser check
        // below still runs.
    }
})();

// Shows a notice in place of the app when the browser is too old to run it.
// The app needs Chrome 111, Firefox 128 and Safari 16.4: what Tailwind 4 needs,
// above Vite's default build target. It replaces the error page of the
// Android app, which Capacitor showed on every WebView whose version name it
// could not read (Cromite WebView on /e/OS reports 1.0.0). It also says when
// the app could not start at all, in place of the loading screen of app.html.
(function () {
    var MESSAGES = {
        de: {
            title: 'Update erforderlich',
            browser:
                'Dieser Browser ist zu alt für Fanfaron.app. Aktualisiere ihn oder öffne fanfaron.app in einem neueren Browser.',
            webview:
                'Fanfaron.app braucht eine neuere Version von Android System WebView. Aktualisiere sie über deinen App-Store und öffne die App dann erneut.',
            failed: 'Fanfaron.app konnte nicht starten. Prüfe deine Verbindung und lade dann neu.',
            reload: 'Neu laden',
        },
        en: {
            title: 'Update needed',
            browser:
                'This browser is too old for Fanfaron.app. Update it, or open fanfaron.app in a more recent browser.',
            webview:
                'Fanfaron.app needs a more recent version of Android System WebView. Update it from your app store, then open the app again.',
            failed: "Fanfaron.app couldn't start. Check your connection, then reload.",
            reload: 'Reload',
        },
        es: {
            title: 'Actualización necesaria',
            browser:
                'Este navegador es demasiado antiguo para Fanfaron.app. Actualízalo o abre fanfaron.app en un navegador más reciente.',
            webview:
                'Fanfaron.app necesita una versión más reciente de Android System WebView. Actualízala desde tu tienda de aplicaciones y vuelve a abrir la app.',
            failed: 'Fanfaron.app no ha podido iniciarse. Comprueba tu conexión y vuelve a cargar.',
            reload: 'Recargar',
        },
        fr: {
            title: 'Mise à jour nécessaire',
            browser:
                'Ce navigateur est trop ancien pour Fanfaron.app. Mettez-le à jour, ou ouvrez fanfaron.app dans un navigateur plus récent.',
            webview:
                'Fanfaron.app a besoin d’une version plus récente d’Android System WebView. Mettez-la à jour depuis votre boutique d’applications, puis rouvrez l’app.',
            failed: 'Fanfaron.app n’a pas pu démarrer. Vérifiez votre connexion, puis rechargez.',
            reload: 'Recharger',
        },
        it: {
            title: 'Aggiornamento necessario',
            browser:
                'Questo browser è troppo vecchio per Fanfaron.app. Aggiornalo o apri fanfaron.app in un browser più recente.',
            webview:
                "Fanfaron.app ha bisogno di una versione più recente di Android System WebView. Aggiornala dal tuo store di app, poi riapri l'app.",
            failed: 'Fanfaron.app non è riuscita ad avviarsi. Controlla la connessione, poi ricarica.',
            reload: 'Ricarica',
        },
        nl: {
            title: 'Update nodig',
            browser:
                'Deze browser is te oud voor Fanfaron.app. Werk hem bij of open fanfaron.app in een recentere browser.',
            webview:
                'Fanfaron.app heeft een recentere versie van Android System WebView nodig. Werk die bij via je appwinkel en open de app daarna opnieuw.',
            failed: 'Fanfaron.app kon niet starten. Controleer je verbinding en laad daarna opnieuw.',
            reload: 'Herladen',
        },
        'pt-PT': {
            title: 'Atualização necessária',
            browser:
                'Este navegador é demasiado antigo para o Fanfaron.app. Atualize-o ou abra fanfaron.app num navegador mais recente.',
            webview:
                'O Fanfaron.app precisa de uma versão mais recente do Android System WebView. Atualize-o na sua loja de apps e volte a abrir a app.',
            failed: 'O Fanfaron.app não conseguiu arrancar. Verifique a ligação e recarregue.',
            reload: 'Recarregar',
        },
    };

    /** Whether the browser has the features of the build target. */
    function isSupported() {
        try {
            // oklch() colors: Chrome 111, Firefox 113, Safari 15.4.
            // Registered custom properties: Chrome 78, Firefox 128, Safari 16.4.
            return Boolean(
                window.CSS &&
                    CSS.supports &&
                    CSS.supports('color', 'oklch(0 0 0)') &&
                    typeof CSS.registerProperty === 'function',
            );
        } catch (error) {
            return false;
        }
    }

    /** Whether there are messages for this language tag. */
    function known(tag) {
        return Object.prototype.hasOwnProperty.call(MESSAGES, tag);
    }

    /** The language of the app: the one picked on this device, then the
     *  browser's, then English. Same order as the part above. */
    function pickLocale() {
        var tags = navigator.languages || [navigator.language || ''];
        var saved = null;
        var base;
        var i;
        try {
            saved = localStorage.getItem('PARAGLIDE_LOCALE');
        } catch (error) {
            // Storage blocked: the browser's language decides.
        }
        if (known(saved)) return saved;
        for (i = 0; i < tags.length; i++) {
            base = String(tags[i]).split('-')[0];
            if (known(tags[i])) return tags[i];
            if (known(base)) return base;
        }
        return 'en';
    }

    /** Covers the page with the notice. */
    function showNotice() {
        var messages = MESSAGES[pickLocale()];
        // Android WebViews add "; wv)" to their user agent.
        var inApp = /; wv\)/.test(navigator.userAgent);

        var style = document.createElement('link');
        style.rel = 'stylesheet';
        style.href = '/browser-check.css';
        document.head.appendChild(style);

        var notice = document.createElement('div');
        notice.id = 'browser-check';
        notice.setAttribute('role', 'alert');
        var title = document.createElement('h1');
        title.textContent = messages.title;
        var body = document.createElement('p');
        body.textContent = inApp ? messages.webview : messages.browser;
        notice.appendChild(title);
        notice.appendChild(body);
        document.body.appendChild(notice);
        // The app never starts, so nothing else takes away its loading screen.
        var boot = document.getElementById('boot');
        if (boot) boot.parentNode.removeChild(boot);
    }

    /** In place of the loading bar of app.html, say that the app could not
     *  start and offer to reload. Only while that screen shows: once the app
     *  has drawn its first page, it takes the screen away. */
    function showFailure() {
        var boot = document.getElementById('boot');
        if (!boot || boot.getAttribute('data-failed') !== null) return;
        var messages = MESSAGES[pickLocale()];
        boot.setAttribute('data-failed', '');
        var track = boot.querySelector('.boot-track');
        if (track) track.parentNode.removeChild(track);
        var text = document.createElement('p');
        text.setAttribute('role', 'alert');
        text.textContent = messages.failed;
        var button = document.createElement('button');
        button.type = 'button';
        button.textContent = messages.reload;
        button.addEventListener('click', function () {
            location.reload();
        });
        boot.appendChild(text);
        boot.appendChild(button);
    }

    if (!isSupported()) {
        if (document.body) {
            showNotice();
        } else {
            document.addEventListener('DOMContentLoaded', showNotice);
        }
        return;
    }
    // The shell starts the app with import(): when its code cannot load, or
    // the start fails, the promise is rejected and nothing handles it. A
    // first visit that loses the network, or a shell whose files a
    // deployment has deleted, would otherwise keep the loading screen forever.
    window.addEventListener('unhandledrejection', showFailure);
})();

// The two requests the app sends first, asked for now rather than once its code
// has arrived: a round trip saved on a slow network. apiFetch sends them so
// that every browser hands over this copy: no-cors, without headers
// (takeBootPreload in src/lib/api.ts). Not in the Android app, whose API is on
// another origin. The public pages do not check the session.
(function () {
    var PUBLIC =
        /^\/(about|billing|legal|pricing|privacy|sales-terms|terms|verify)(\/|$)/;
    var paths = ['/api/config'];
    var link;
    var i;
    try {
        if (
            window.Capacitor &&
            window.Capacitor.isNativePlatform &&
            window.Capacitor.isNativePlatform()
        ) {
            return;
        }
        if (!PUBLIC.test(location.pathname)) paths.push('/api/auth/me');
        for (i = 0; i < paths.length; i++) {
            link = document.createElement('link');
            link.rel = 'preload';
            link.as = 'fetch';
            link.href = paths[i];
            document.head.appendChild(link);
        }
    } catch (error) {
        // The app sends the requests itself.
    }
})();
