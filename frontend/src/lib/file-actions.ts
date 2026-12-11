import { Capacitor } from '@capacitor/core';
import { apiFetch, apiUrl } from '#lib/api.ts';
import { localSharableUri } from '#lib/offline/files.ts';

interface FileAction {
    /** MIME type, used to pick the opening app on native. */
    mimeType?: string;
    /** Human-readable name for the staged file (shown by the opening app). */
    fileName: string;
}

/** Hand a blob to the browser as a download under the given name. */
function saveBlob(blob: Blob, fileName: string): void {
    const objectUrl = URL.createObjectURL(blob);
    try {
        const a = document.createElement('a');
        a.href = objectUrl;
        a.download = fileName;
        document.body.appendChild(a);
        a.click();
        a.remove();
    } finally {
        URL.revokeObjectURL(objectUrl);
    }
}

/** Stage a file locally and hand it to the OS default app. */
async function openNative(url: string, opts: FileAction): Promise<void> {
    const path = await localSharableUri(url, opts.fileName);
    const { FileOpener } = await import(
        '@capawesome-team/capacitor-file-opener'
    );
    await FileOpener.openFile({ path, mimeType: opts.mimeType });
}

/** Open a file in the OS default app (native) or download it (web/desktop). */
export async function openFile(url: string, opts: FileAction): Promise<void> {
    if (Capacitor.isNativePlatform()) {
        await openNative(url, opts);
        return;
    }
    // Web (desktop): download under the real name rather than opening a tab.
    // Fetch to a blob first so it works cross-origin too — a bare <a download>
    // is ignored across origins (e.g. the S3 media host in prod), whereas a
    // blob: URL is same-origin so the `download` attribute is always honoured.
    const response = await fetch(url);
    if (!response.ok) throw new Error(`download failed: ${response.status}`);
    saveBlob(await response.blob(), opts.fileName);
}

/** Download an API endpoint's response as a file.
 *
 * Unlike openFile this goes through apiFetch on the web, because the route is
 * behind the session bearer token; the native path already sends auth headers
 * of its own. */
export async function downloadApiFile(
    path: string,
    opts: FileAction,
): Promise<void> {
    if (Capacitor.isNativePlatform()) {
        await openNative(apiUrl(path), opts);
        return;
    }
    const response = await apiFetch(path);
    if (!response.ok) throw new Error(`download failed: ${response.status}`);
    saveBlob(await response.blob(), opts.fileName);
}
