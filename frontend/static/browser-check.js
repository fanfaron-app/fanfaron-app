// Shows a notice in place of the app when the browser is too old to run it.
// The app needs Chrome 111, Firefox 128 and Safari 16.4: what Tailwind 4 needs,
// above Vite's default build target. This file stays in ES5, so that those old
// browsers can still run it. lang.js is not ES5, so this file picks the
// language itself. It replaces the error page of the Android app,
// which Capacitor showed on every WebView whose version name it could not read
// (Cromite WebView on /e/OS reports 1.0.0).
(function () {
    var MESSAGES = {
        de: {
            title: 'Update erforderlich',
            browser:
                'Dieser Browser ist zu alt für Fanfaron.app. Aktualisiere ihn oder öffne fanfaron.app in einem neueren Browser.',
            webview:
                'Fanfaron.app braucht eine neuere Version von Android System WebView. Aktualisiere sie über deinen App-Store und öffne die App dann erneut.',
        },
        en: {
            title: 'Update needed',
            browser:
                'This browser is too old for Fanfaron.app. Update it, or open fanfaron.app in a more recent browser.',
            webview:
                'Fanfaron.app needs a more recent version of Android System WebView. Update it from your app store, then open the app again.',
        },
        es: {
            title: 'Actualización necesaria',
            browser:
                'Este navegador es demasiado antiguo para Fanfaron.app. Actualízalo o abre fanfaron.app en un navegador más reciente.',
            webview:
                'Fanfaron.app necesita una versión más reciente de Android System WebView. Actualízala desde tu tienda de aplicaciones y vuelve a abrir la app.',
        },
        fr: {
            title: 'Mise à jour nécessaire',
            browser:
                'Ce navigateur est trop ancien pour Fanfaron.app. Mettez-le à jour, ou ouvrez fanfaron.app dans un navigateur plus récent.',
            webview:
                'Fanfaron.app a besoin d’une version plus récente d’Android System WebView. Mettez-la à jour depuis votre boutique d’applications, puis rouvrez l’app.',
        },
        it: {
            title: 'Aggiornamento necessario',
            browser:
                'Questo browser è troppo vecchio per Fanfaron.app. Aggiornalo o apri fanfaron.app in un browser più recente.',
            webview:
                "Fanfaron.app ha bisogno di una versione più recente di Android System WebView. Aggiornala dal tuo store di app, poi riapri l'app.",
        },
        nl: {
            title: 'Update nodig',
            browser:
                'Deze browser is te oud voor Fanfaron.app. Werk hem bij of open fanfaron.app in een recentere browser.',
            webview:
                'Fanfaron.app heeft een recentere versie van Android System WebView nodig. Werk die bij via je appwinkel en open de app daarna opnieuw.',
        },
        'pt-PT': {
            title: 'Atualização necessária',
            browser:
                'Este navegador é demasiado antigo para o Fanfaron.app. Atualize-o ou abra fanfaron.app num navegador mais recente.',
            webview:
                'O Fanfaron.app precisa de uma versão mais recente do Android System WebView. Atualize-o na sua loja de apps e volte a abrir a app.',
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
     *  browser's, then English. Same order as lang.js. */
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

    if (isSupported()) return;
    if (document.body) {
        showNotice();
    } else {
        document.addEventListener('DOMContentLoaded', showNotice);
    }
})();
