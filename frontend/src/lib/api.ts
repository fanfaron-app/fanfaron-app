import { setClientHeaders } from '#lib/client-version.ts';
import { answeredByServer, readLegacyResponse } from '#lib/offline/legacy.ts';
import { getLocale } from '#lib/paraglide/runtime.js';
import { getSessionId } from '#lib/session-id.ts';
import {
    confirmConnected,
    connectivityEpoch,
    reportAnswered,
    setClientOutdated,
    setMaintenance,
    setReachable,
} from '#lib/stores/network.ts';

/** Base URL for API calls. Empty by default (relative), set VITE_API_URL for mobile builds. */
export const API_BASE = import.meta.env.VITE_API_URL || '';

/** Build a full API URL from a path.
 *
 * Absolute URLs are returned unchanged: in production the API returns absolute
 * S3 (Garage) URLs for files, while local/dev returns relative `/uploads/…` and
 * `/api/…` paths that need the API base prepended. */
export function apiUrl(path: string): string {
    if (/^https?:\/\//i.test(path)) return path;
    return `${API_BASE}${path}`;
}

/** The public address of a page of the app, for links shared outside it. The
 *  app built for the phone runs on a local address, so the address of the
 *  server is used there. */
export function siteUrl(path: string): string {
    return `${API_BASE || window.location.origin}${path}`;
}

/** Callback called on 401 response. Set by auth store. `leave` is false when
 *  the caller asked to stay on its page. */
let onUnauthorized: ((leave: boolean) => void) | null = null;

/** Register callback for 401 handling. */
export function setUnauthorizedHandler(handler: (leave: boolean) => void) {
    onUnauthorized = handler;
}

/** Callback called when the server refuses a write because the band is
 *  read-only. Set by auth store, to reload the bands' state. */
let onBandReadOnly: (() => void) | null = null;

/** Register callback for a refusal from a read-only band. */
export function setBandReadOnlyHandler(handler: () => void) {
    onBandReadOnly = handler;
}

export interface ApiFetchOptions {
    /** On a 401, sign out but stay on the page instead of going to sign in. */
    stayOnUnauthorized?: boolean;
}

/** Headers every API call carries, whatever the transport.
 *
 * Shared with apiUpload, which speaks XHR rather than fetch: uploads are the
 * one case fetch cannot report progress for. Anything that belongs on every
 * request goes here, or the two transports drift apart. */
export async function buildApiHeaders(init?: HeadersInit): Promise<Headers> {
    const headers = new Headers(init);

    // Tell the backend which UI locale to use for server-generated content
    // (e.g. a new fanfare's default instrument and event-type names).
    headers.set('Accept-Language', getLocale());
    await setClientHeaders(headers);

    const sessionId = await getSessionId();
    if (sessionId) {
        headers.set('Authorization', `Bearer ${sessionId}`);
    }

    return headers;
}

/** React to the app-wide signals a response carries, whatever the transport.
 *
 * `sentEpoch` is what the connectivity store handed out when the request left,
 * and it decides how much the response is allowed to say: always that the
 * server answered, and — only for a request that left after the last reported
 * loss — that the interface is there too. */
export function handleResponseSignals(
    status: number,
    headers: Headers,
    sentEpoch: number,
    { stayOnUnauthorized = false }: ApiFetchOptions = {},
): void {
    // Any response (even 4xx/5xx) means the server answered. The network
    // first: the probe that reportAnswered asks for runs only once the device
    // counts as connected.
    confirmConnected(sentEpoch);
    reportAnswered();

    // A 503 carrying the maintenance marker flips the whole app into the
    // maintenance screen, covering the case where it's enabled mid-session.
    if (status === 503 && headers.get('X-Maintenance')) {
        setMaintenance(true);
    }

    // The API no longer serves this build: the app asks for an update.
    if (status === 426 && headers.get('X-Client-Outdated')) {
        setClientOutdated();
    }

    if (status === 401 && onUnauthorized) {
        onUnauthorized(!stayOnUnauthorized);
    }

    // The app showed the band as changeable: its cover ran out since the
    // profile was read. Reloading it brings the banner and the guards.
    if (status === 403 && headers.get('X-Band-Read-Only') && onBandReadOnly) {
        onBandReadOnly();
    }
}

/** Statuses a proxy answers with when the server behind it is down.
 *
 * Not 504. nginx and Apache send it after 60 s, and the deadline below gives up
 * on most requests well before that. So a 504 only comes back for a long
 * request, such as an upload, and it means the server is slow, not down. */
const GATEWAY_STATUSES = new Set([502, 503]);

/** Whether a response comes from a proxy that could not reach the server,
 *  rather than from the server itself.
 *
 * The status is not enough: the server also answers 503, for maintenance or
 * when it cannot send text messages. But the routes the app calls answer their
 * errors in JSON, while the error page of a proxy (nginx, Apache, Caddy) is
 * HTML or empty. */
export function isGatewayFailure(status: number, headers: Headers): boolean {
    if (!GATEWAY_STATUSES.has(status)) return false;
    return !headers.get('content-type')?.includes('json');
}

/** Thrown when a proxy answered for a server that is down. The app handles it
 *  like a lost network: it is not an `ApiError`, so a load shows the offline
 *  page instead of leaving it. */
export class ServerDownError extends Error {
    constructor(readonly status: number) {
        super(`The server is down (${status})`);
        this.name = 'ServerDownError';
    }
}

// ---- Deadlines ----
// The failure that hurts on a phone is not the clean disconnection — that one
// fails at once, and the screens keep their saved copy — but the socket that stays
// open with nothing coming through, which is what a radio does on the way out
// of coverage. Such a request never settles, so without a deadline the screen
// spins for as long as the user is willing to look at it, and nothing downstream
// ever gets the failure it would need in order to retry.
//
// Two values because one cannot fit both: a list backing a screen someone is
// waiting in front of, and a manifest whose server-side cost grows with the
// library it describes. Erring long is cheap here — the deadline exists to
// bound a hang, not to enforce a service level.
export const DEADLINE_DEFAULT = 15_000;
const DEADLINE_LONG = 60_000;

/** Requests whose legitimate duration grows with the data, not with the screen. */
const LONG_PATHS = [/\/pieces\/manifest(\?|$)/];

/** How long `path` may hang before it is given up on. */
function deadlineFor(path: string): number {
    return LONG_PATHS.some((re) => re.test(path))
        ? DEADLINE_LONG
        : DEADLINE_DEFAULT;
}

/**
 * An abort signal that fires after `ms`, and also when `external` does.
 *
 * Composed by hand rather than with `AbortSignal.any`, which only reached the
 * Android WebView in Chrome 116 while the app builds against minSdk 24. The
 * timer is deliberately never cleared: clearing it once `fetch` resolves would
 * bound the headers and leave the body unbounded, and a stalled body is exactly
 * the shape the failure takes. Aborting a request that has already completed
 * does nothing, so the cost of letting it fire is a timer.
 */
export function withDeadline(
    ms: number,
    external?: AbortSignal | null,
): AbortSignal {
    const controller = new AbortController();
    setTimeout(
        () => controller.abort(new DOMException('Deadline', 'TimeoutError')),
        ms,
    );
    if (external) {
        if (external.aborted) controller.abort(external.reason);
        else
            external.addEventListener(
                'abort',
                () => controller.abort(external.reason),
                { once: true },
            );
    }
    return controller.signal;
}

/** The preloads of static/boot.js already handed to a request. */
const takenPreloads = new Set<string>();

/** How long after the page started a preload may still answer: past that,
 *  its answer may no longer hold, such as a session ended meanwhile. */
const PRELOAD_LIFETIME_MS = 10_000;

/**
 * Whether this request can take the answer static/boot.js preloaded: the first
 * GET of that address, on the page's own origin, while the app starts. Such a request leaves bare, in
 * no-cors mode and without headers, since that is the only request every
 * browser matches with a preload. Firefox ignores a preload for a request with
 * headers of its own, and WebKit (bug 236009) for any request in cors mode. On
 * the page's own origin, a no-cors answer can still be read.
 */
function takeBootPreload(path: string, init?: RequestInit): boolean {
    if (typeof document === 'undefined') return false;
    if (performance.now() > PRELOAD_LIFETIME_MS) return false;
    if (init?.method || init?.headers || init?.body) return false;
    const url = new URL(apiUrl(path), document.baseURI);
    if (url.origin !== location.origin || takenPreloads.has(url.href)) {
        return false;
    }
    const links = document.querySelectorAll<HTMLLinkElement>(
        'link[rel="preload"][as="fetch"]',
    );
    if (![...links].some((link) => link.href === url.href)) return false;
    takenPreloads.add(url.href);
    return true;
}

/** Fetch wrapper that handles 401 and includes credentials. Offline reads come
 *  from the queries saved on the device (offline/persister.ts), not from here,
 *  but for a library kept by an older version (offline/legacy.ts). */
export async function apiFetch(
    path: string,
    init?: RequestInit,
    options: ApiFetchOptions = {},
): Promise<Response> {
    const bare = takeBootPreload(path, init);
    const headers = bare ? undefined : await buildApiHeaders(init?.headers);

    // Read before the request leaves: what comes back can only vouch for the
    // interface if nothing reported it lost in the meantime.
    const sentEpoch = connectivityEpoch();

    /** The server is out of reach: a read of a library kept offline by an
     *  older version of the app answers from what it kept, if anything. */
    const fallBack = async (err: unknown): Promise<Response> => {
        setReachable(false);
        const method = (init?.method ?? 'GET').toUpperCase();
        const kept = method === 'GET' ? await readLegacyResponse(path) : null;
        if (kept) return kept;
        throw err;
    };

    let response: Response;
    try {
        response = await fetch(apiUrl(path), {
            ...init,
            headers,
            credentials: 'include',
            ...(bare && { mode: 'no-cors' as const }),
            signal: withDeadline(deadlineFor(path), init?.signal),
        });
    } catch (err) {
        return fallBack(err);
    }

    if (isGatewayFailure(response.status, response.headers)) {
        // The proxy answered, so the device has a network. The server is down:
        // a deployment, or a crash.
        confirmConnected(sentEpoch);
        void response.body?.cancel();
        return fallBack(new ServerDownError(response.status));
    }

    handleResponseSignals(
        response.status,
        response.headers,
        sentEpoch,
        options,
    );
    answeredByServer(path);

    return response;
}
