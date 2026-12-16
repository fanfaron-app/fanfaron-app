// How far a PDF is from being on screen, for a determinate progress bar.

/** The part of the bar the download fills. Drawing the pages fills the rest. */
export const DOWNLOAD_SHARE = 0.9;

/** The share of the file received, or undefined when the size is unknown. */
export function downloadedShare(
    loaded: number,
    total: number,
): number | undefined {
    if (!(total > 0)) return undefined;
    return Math.min(1, loaded / total);
}

/** Progress from 0 to 1, or undefined while the download size is unknown. */
export function pdfProgress(
    downloaded: number | undefined,
    pagesDone: number,
    numPages: number,
): number | undefined {
    if (downloaded === undefined) return undefined;
    const pages = numPages > 0 ? Math.min(1, pagesDone / numPages) : 0;
    return downloaded * DOWNLOAD_SHARE + pages * (1 - DOWNLOAD_SHARE);
}
