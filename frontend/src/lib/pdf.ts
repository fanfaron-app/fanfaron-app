// pdf.js loading, shared by the reader and the attachment thumbnails.
//
// The asset paths live here rather than in either component: they point at files
// copied out of pdfjs-dist at build time, and two copies of them would drift the
// day that directory moves — silently, since a missing font only shows as a
// blank glyph.

import type * as Pdfjs from 'pdfjs-dist/legacy/build/pdf.mjs';
import '#lib/pdf-polyfills.ts';
import pdfWorkerUrl from '#lib/pdf.worker.ts?worker&url';

// The release, not a hand-written string: `vite.config.ts` reads it from
// pdfjs-dist and defines it here, and writes the files to the matching
// directory. The version is in the path because the filenames underneath are
// fixed while their contents are not — which is what lets nginx call them
// immutable and the service worker keep them.
const BASE = `/pdfjs/${__PDFJS_VERSION__}`;

/** pdf.js runtime assets, bundled locally so rendering works fully offline. */
export const PDF_ASSETS = {
    standardFontDataUrl: `${BASE}/standard_fonts/`,
    wasmUrl: `${BASE}/wasm/`,
    iccUrl: `${BASE}/iccs/`,
};

/**
 * Every file the three directories above hold, enumerated at build time.
 *
 * pdf.js fetches from them lazily, per document, so keeping the library offline
 * downloads the parts without downloading what draws them. The offline sync
 * warms this list for that reason — see `warmRenderer` in offline/library.ts.
 */
export const PDF_ASSET_URLS = __PDFJS_ASSETS__.map((path) => `${BASE}/${path}`);

let loading: Promise<typeof Pdfjs> | null = null;

/** Load pdf.js and point it at the bundled worker.
 *
 * Memoised: a page showing several PDFs asks for it once per document, and the
 * worker source only needs setting the first time.
 *
 * The legacy build, not the default one: pdf.js 6 calls JavaScript added in
 * 2025–2026 (`Map.prototype.getOrInsertComputed`, `Math.sumPrecise`) without
 * polyfills, so no PDF opened on Safari before 26.2, Chrome before 145 or
 * Firefox before 144. The legacy build carries the polyfills.
 *
 * The legacy build still aims at Safari 18. `pdf-polyfills.ts` fills what it
 * leaves out for older Safari, on the page and in the worker. */
export function loadPdfjs(): Promise<typeof Pdfjs> {
    loading ??= (async () => {
        const pdfjs = await import('pdfjs-dist/legacy/build/pdf.mjs');
        pdfjs.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;
        return pdfjs;
    })();
    return loading;
}
