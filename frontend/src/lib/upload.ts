// Uploads, and only uploads, go out over XMLHttpRequest.
//
// fetch cannot report how much of a request body has gone out: the body is not
// observable, and request streams do not help either — they measure the moment
// the browser *takes* a chunk from the stream, not the moment it reaches the
// wire. A progress API for fetch is being specified, but until it ships,
// xhr.upload is the only way to put a real number on screen. Everything else
// stays on apiFetch, which keeps the offline read-through cache that makes no
// sense for a POST.
import {
    apiUrl,
    buildApiHeaders,
    handleResponseSignals,
    isGatewayFailure,
} from '#lib/api.ts';
import {
    confirmConnected,
    connectivityEpoch,
    setReachable,
} from '#lib/stores/network.ts';

/** Most a single request body may weigh.
 *
 * nginx enforces its own ceiling (`client_max_body_size`, in the deployment's
 * configuration) and answers 413 once it is crossed —
 * after the whole body has been sent, which is the worst possible moment on a
 * slow link. This sits a little under it, leaving room for the multipart
 * envelope and the text fields that travel alongside the files. */
export const MAX_REQUEST_BYTES = 28 * 1024 * 1024;

/** Total weight of a set of files. */
export function totalSize(files: File[]): number {
    return files.reduce((sum, file) => sum + file.size, 0);
}

export interface UploadProgress {
    /** Bytes handed to the network stack so far. */
    loaded: number;
    /** Total bytes of the request body. */
    total: number;
}

export interface UploadOptions {
    method?: string;
    onProgress?: (progress: UploadProgress) => void;
    signal?: AbortSignal;
}

/** Statuses that must not carry a body, which the Response constructor rejects. */
const BODILESS_STATUSES = new Set([204, 205, 304]);

/** Turn the CRLF-separated header blob XHR hands back into a Headers. */
function parseHeaders(raw: string): Headers {
    const headers = new Headers();
    for (const line of raw.trim().split(/[\r\n]+/)) {
        const separator = line.indexOf(':');
        if (separator === -1) continue;
        headers.append(
            line.slice(0, separator).trim(),
            line.slice(separator + 1).trim(),
        );
    }
    return headers;
}

/** POST a body with progress reporting, returning the same Response shape as
 * apiFetch so call sites keep reading `response.ok` and `response.json()`. */
export async function apiUpload(
    path: string,
    body: FormData,
    { method = 'POST', onProgress, signal }: UploadOptions = {},
): Promise<Response> {
    const headers = await buildApiHeaders();
    // Read before the request leaves, exactly as apiFetch does.
    const sentEpoch = connectivityEpoch();

    return new Promise<Response>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open(method, apiUrl(path));
        xhr.withCredentials = true;
        for (const [key, value] of headers) {
            xhr.setRequestHeader(key, value);
        }

        if (onProgress) {
            xhr.upload.addEventListener('progress', (event) => {
                if (event.lengthComputable) {
                    onProgress({ loaded: event.loaded, total: event.total });
                }
            });
        }

        const abort = () => xhr.abort();
        signal?.addEventListener('abort', abort);

        const failNetwork = () => {
            // A network-level failure means the server is unreachable. There is
            // no cache to fall back on here: a POST has nothing to read back.
            setReachable(false);
            reject(new Error(`Upload to ${path} failed`));
        };

        xhr.addEventListener('load', () => {
            // A blocked request reaches `load` with status 0 and no headers;
            // that is a network failure, not a response worth returning.
            if (xhr.status === 0) {
                failNetwork();
                return;
            }
            const responseHeaders = parseHeaders(xhr.getAllResponseHeaders());
            // A proxy answered for a server that is down: as apiFetch does.
            if (isGatewayFailure(xhr.status, responseHeaders)) {
                confirmConnected(sentEpoch);
                failNetwork();
                return;
            }
            handleResponseSignals(xhr.status, responseHeaders, sentEpoch);
            resolve(
                new Response(
                    BODILESS_STATUSES.has(xhr.status) ? null : xhr.response,
                    {
                        status: xhr.status,
                        statusText: xhr.statusText,
                        headers: responseHeaders,
                    },
                ),
            );
        });
        xhr.addEventListener('error', failNetwork);
        xhr.addEventListener('timeout', failNetwork);
        xhr.addEventListener('abort', () =>
            reject(new DOMException('Upload aborted', 'AbortError')),
        );
        xhr.addEventListener('loadend', () =>
            signal?.removeEventListener('abort', abort),
        );

        xhr.send(body);
    });
}
