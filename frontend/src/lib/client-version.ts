import { Capacitor } from '@capacitor/core';
import { version } from '$app/env';

/** Where the app runs: `android`, `ios`, `pwa` (installed from the browser) or
 *  `web`. */
export function clientPlatform(): string {
    const platform = Capacitor.getPlatform();
    if (platform !== 'web') return platform;
    const installed =
        typeof matchMedia === 'function' &&
        matchMedia('(display-mode: standalone)').matches;
    return installed ? 'pwa' : 'web';
}

// How long to wait for the native app to give its build. Every API call waits
// for it, so a plugin that never answers must not hold them up.
const NATIVE_BUILD_TIMEOUT_MS = 1000;

let nativeBuild: Promise<string | null> | undefined;

/** The build of the native app (Android versionCode), read once. Null on the
 *  web, or if the app cannot say in time. */
function readNativeBuild(): Promise<string | null> {
    if (!Capacitor.isNativePlatform()) return Promise.resolve(null);
    nativeBuild ??= Promise.race([
        import('@capacitor/app')
            .then(({ App }) => App.getInfo())
            .then((info) => info.build),
        new Promise<null>((resolve) =>
            setTimeout(() => resolve(null), NATIVE_BUILD_TIMEOUT_MS),
        ),
    ]).catch(() => null);
    return nativeBuild;
}

/** Tell the API which version of the app sends the request, so that it knows
 *  when no one runs an old version any more. */
export async function setClientHeaders(headers: Headers): Promise<void> {
    headers.set('X-Client-Build', version);
    headers.set('X-Client-Platform', clientPlatform());
    const native = await readNativeBuild();
    if (native) headers.set('X-Client-Native', native);
}
