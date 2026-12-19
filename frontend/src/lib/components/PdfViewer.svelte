<script module lang="ts">
/** Pages a viewer has stopped showing, held instead of dropped: swiping to the
 *  next tune retires the current one, and the neighbour panel behind the swipe
 *  asks for that very document a moment later — as does the reader who swipes
 *  straight back. These are the canvases themselves, never copies; whoever asks
 *  next takes them, and returns them here when it retires them in turn. */
const retiredPages = new Map<string, HTMLCanvasElement[]>();

/** Held rasters are the expensive kind of memory, so the budget is counted in
 *  pixels rather than documents: a phone's parts are small enough that a few
 *  fit, a desktop-width sheet takes the whole allowance on its own. Four bytes
 *  a pixel, so this is roughly 32 MB. */
const RETIRED_PIXEL_BUDGET = 8_000_000;

function pageKey(url: string, width: number): string {
    return `${width}\n${url}`;
}

function pixelsOf(pages: HTMLCanvasElement[]): number {
    return pages.reduce((total, page) => total + page.width * page.height, 0);
}

/** Hold on to pages being removed from a container, evicting the documents
 *  retired longest ago once the budget is spent. */
function retirePages(
    url: string,
    width: number,
    pages: HTMLCanvasElement[],
): void {
    if (pages.length === 0) return;
    const key = pageKey(url, width);
    // Re-inserting moves the entry to the end, which is what makes the eviction
    // below least-recently-used rather than first-in.
    retiredPages.delete(key);
    retiredPages.set(key, pages);
    let held = 0;
    for (const set of retiredPages.values()) held += pixelsOf(set);
    for (const [oldest, set] of retiredPages) {
        if (held <= RETIRED_PIXEL_BUDGET) break;
        retiredPages.delete(oldest);
        held -= pixelsOf(set);
        // Letting go of the reference is not enough: Safari keeps detached
        // canvases in a store of its own and counts them against a total
        // budget, so a page has to be shrunk to nothing to be given back.
        // pdf.js zeroes its own discarded canvases for the same reason.
        for (const page of set) {
            page.width = 0;
            page.height = 0;
        }
    }
}

/** The ceiling the pdf.js viewer puts on one canvas, and the lower one it
 *  forces on phones — where the platform is stricter (iOS refuses a canvas over
 *  16.7 Mpx outright, and counts every live one against a few hundred MB) and
 *  memory is scarcer. Read at render time rather than at import: the module is
 *  loaded where `navigator` may not exist. */
function canvasPixelCeiling(): number {
    return /Android|iP(hone|ad|od)/.test(navigator.userAgent)
        ? 5_242_880
        : 2 ** 25;
}

/** Take over pages already rendered for the same document at the same width:
 *  from a neighbour panel still showing it, or from the ones retired above.
 *  Either way this is a copy or a hand-over, where rendering is a fetch, a
 *  parse and a rasterisation. Returns null when there is nothing to take, and
 *  the caller renders as usual. */
function adoptRenderedPages(
    url: string,
    width: number,
    exclude: HTMLElement,
): HTMLCanvasElement[] | null {
    const selector = `canvas[data-pdf-url="${CSS.escape(url)}"]`;
    const source = Array.from(
        document.querySelectorAll<HTMLCanvasElement>(selector),
    ).find((c) => !exclude.contains(c) && c.dataset.pdfWidth === String(width));
    // Pages are only ever attached as a complete set, so a match means the
    // whole document is there — no half-rendered document can be picked up.
    const onScreen = Array.from(
        source?.parentElement?.querySelectorAll<HTMLCanvasElement>(selector) ??
            [],
    );
    // A panel still showing the document keeps its own pages, so it gets a
    // copy; retired ones have no owner left and are handed over as they are.
    if (onScreen.length > 0) {
        return onScreen.map((page) => {
            const copy = document.createElement('canvas');
            copy.width = page.width;
            copy.height = page.height;
            copy.className = page.className;
            copy.dataset.pdfUrl = url;
            copy.dataset.pdfWidth = String(width);
            copy.getContext('2d')?.drawImage(page, 0, 0);
            return copy;
        });
    }
    const key = pageKey(url, width);
    const retired = retiredPages.get(key);
    if (!retired) return null;
    retiredPages.delete(key);
    return retired;
}
</script>

<script lang="ts">
import type {
    PDFDocumentLoadingTask,
    RenderTask,
} from 'pdfjs-dist/legacy/build/pdf.mjs';
import { untrack } from 'svelte';
import { browser } from '$app/env';
import LinearProgress from '#lib/components/LinearProgress.svelte';
import { getBytes } from '#lib/offline/files.ts';
import * as m from '#lib/paraglide/messages.js';
import { loadPdfjs, PDF_ASSETS } from '#lib/pdf.ts';
import { downloadedShare, pdfProgress } from '#lib/pdf-progress.ts';
import { covers, detailRegion, MIN_ZOOM, type Region } from '#lib/zoom.ts';

interface Props {
    url: string;
    /** Drop the frame around each page and rule between them instead.
     *
     *  For the full-screen reader, where the sheet is the whole screen and a
     *  border only eats into it. Everywhere else a PDF sits among other things
     *  — an announcement's attachments — and the frame is what tells it apart
     *  from them. */
    flush?: boolean;
    /** Called with the document's URL once its pages are on screen, or once
     *  it failed to show. Work that would slow the render down can wait for
     *  it. */
    onsettled?: (url: string) => void;
    /** How many times the width of its frame the document is shown at. */
    zoom?: number;
    /** The scroll port the zoomed document moves in. Its visible part is
     *  drawn again, sharp, once the zoom or the scrolling stops. */
    scroller?: HTMLElement;
}

const {
    url,
    flush = false,
    onsettled,
    zoom = MIN_ZOOM,
    scroller,
}: Props = $props();

/** Style a set of pages for the way this viewer shows them.
 *
 *  Applied to adopted pages as well as freshly rendered ones: a page handed
 *  over by another viewer carries that viewer's classes, and two viewers
 *  showing the same document at the same width need not agree on `flush`. */
function stylePages(pages: HTMLCanvasElement[]): void {
    for (const [index, page] of pages.entries()) {
        page.className = flush
            ? `w-full h-auto bg-white${index > 0 ? ' border-t border-surface-300-700' : ''}`
            : 'w-full h-auto rounded-lg border border-surface-200-800 bg-white';
    }
}

// The frame gives the width the pages are rendered at, whatever the zoom; the
// container holds the pages, at the frame's width times the zoom.
let frame: HTMLDivElement | undefined = $state();
let container: HTMLDivElement | undefined = $state();
let detailLayer: HTMLDivElement | undefined = $state();
let loading = $state(true);
let failed = $state(false);
// How far the document being loaded is from being on screen, from 0 to 1.
// Undefined while the download size is unknown: the bar is indeterminate then.
let progress: number | undefined = $state();
// Pages stay on screen across a re-render of the same document at another
// width, so a resize never blanks the sheet being read.
let hasPages = $state(false);
// Which document the pages on screen belong to, and at which width, so a
// render for a different one knows it must not leave them up — and so they can
// be retired under the right key rather than thrown away.
let renderedUrl: string | null = null;
let renderedWidth = 0;
let renderToken = 0;
let lastWidth = 0;
// The render in progress, so that a newer one can stop it at once rather than
// let it finish its page and its download.
let renderLoading: PDFDocumentLoadingTask | null = null;
let renderTask: RenderTask | null = null;

/** Stop the render in progress: its pages are no longer wanted. */
function stopRender(): void {
    renderToken++;
    renderTask?.cancel();
    renderTask = null;
    const loading = renderLoading;
    renderLoading = null;
    loading?.destroy().catch((error: unknown) => {
        console.error('Could not stop the PDF worker', error);
    });
}

/** Put `pages` on screen, retiring whatever they replace. */
function showPages(
    el: HTMLDivElement,
    pages: HTMLCanvasElement[],
    url: string | null,
    width: number,
): void {
    if (renderedUrl) {
        retirePages(
            renderedUrl,
            renderedWidth,
            Array.from(el.children) as HTMLCanvasElement[],
        );
    }
    stylePages(pages);
    el.replaceChildren(...pages);
    if (url !== renderedUrl) releaseDetailDocument();
    renderedUrl = url;
    renderedWidth = width;
    hasPages = pages.length > 0;
    // The sharp parts were drawn over the pages just replaced.
    clearDetails();
    // Untracked: this runs inside the render effect, which must not run
    // again, and render every page again, on each step of a zoom.
    if (untrack(() => zoom) > MIN_ZOOM) scheduleDetails(0);
}

// The zoomed view. The pages are never rendered again for a zoom: they stay at
// the width of the frame, and the browser stretches them. Once the zoom or the
// scrolling stops, the part of each page in view is drawn again at the screen's
// resolution, on a canvas laid over the page. That is what the pdf.js viewer
// does past its canvas ceiling, which a tablet reaches at about 1.2×.

/** How long a zoom waits before its sharp parts are drawn, as in pdf.js. */
const ZOOM_SETTLE_MS = 400;
/** How long the scrolling waits. */
const SCROLL_SETTLE_MS = 120;

/** A sharp part of a page, laid over it. */
interface Detail {
    canvas: HTMLCanvasElement;
    page: number;
    /** The zoom, and the width of the page on screen, it was drawn for. */
    zoom: number;
    pageWidth: number;
    /** What it covers, in CSS pixels of the page as shown. */
    region: Region;
}

let details: Detail[] = [];
let detailToken = 0;
let detailTask: RenderTask | null = null;
let detailTimer: ReturnType<typeof setTimeout> | undefined;
let detailDue = 0;
// The document stays open while the reader is zoomed, so that each scroll does
// not parse it again. It is closed at the end of the zoom.
let detailDocument: Promise<PDFDocumentLoadingTask> | null = null;
let detailDocumentUrl: string | null = null;

/** Draw the sharp parts after `delay`, or later if a draw is already due
 *  later: a pinch keeps scrolling, and the end of the zoom is what counts. */
function scheduleDetails(delay: number): void {
    const due = performance.now() + delay;
    if (detailTimer !== undefined && detailDue >= due) return;
    clearTimeout(detailTimer);
    detailDue = due;
    detailTimer = setTimeout(() => {
        detailTimer = undefined;
        void drawDetails();
    }, delay);
}

/** Stop a draw in progress: what it draws no longer matches the screen. */
function cancelDetails(): void {
    detailToken++;
    clearTimeout(detailTimer);
    detailTimer = undefined;
    detailTask?.cancel();
    detailTask = null;
}

/** Shrink a canvas to nothing, which is what gives its memory back on Safari. */
function dropCanvas(canvas: HTMLCanvasElement): void {
    canvas.remove();
    canvas.width = 0;
    canvas.height = 0;
}

/** Drop every sharp part. */
function clearDetails(): void {
    cancelDetails();
    for (const detail of details) dropCanvas(detail.canvas);
    details = [];
}

/** Close the document the sharp parts are drawn from, and stop its worker. */
function releaseDetailDocument(): void {
    const pending = detailDocument;
    detailDocument = null;
    detailDocumentUrl = null;
    // Destroyed once it exists, even when it was still being opened.
    pending
        ?.then((task) => task.destroy())
        .catch((error: unknown) => {
            console.error('Could not stop the PDF worker', error);
        });
}

/** The document the sharp parts are drawn from, opened once per zoom. Kept
 *  as a promise from the first call, so that two draws never open it twice. */
function openDetailDocument(src: string) {
    if (!detailDocument || detailDocumentUrl !== src) {
        releaseDetailDocument();
        detailDocumentUrl = src;
        detailDocument = (async () => {
            const pdfjs = await loadPdfjs();
            const bytes = await getBytes(src);
            return pdfjs.getDocument(
                bytes
                    ? { data: bytes, ...PDF_ASSETS }
                    : { url: src, disableRange: true, ...PDF_ASSETS },
            );
        })();
    }
    return detailDocument.then((task) => task.promise);
}

/** Where a page's drawing is on screen: its box without its border. */
function drawingBox(page: HTMLCanvasElement): Region {
    const rect = page.getBoundingClientRect();
    const style = getComputedStyle(page);
    const top = Number.parseFloat(style.borderTopWidth) || 0;
    const right = Number.parseFloat(style.borderRightWidth) || 0;
    const bottom = Number.parseFloat(style.borderBottomWidth) || 0;
    const left = Number.parseFloat(style.borderLeftWidth) || 0;
    return {
        x: rect.left + left,
        y: rect.top + top,
        width: rect.width - left - right,
        height: rect.height - top - bottom,
    };
}

/** Draw the part of each page in view sharp, where the stretched page is not. */
async function drawDetails(): Promise<void> {
    cancelDetails();
    const token = detailToken;
    const port = scroller;
    const layer = detailLayer;
    const el = container;
    const src = renderedUrl;
    if (!port || !layer || !el || !src || zoom <= MIN_ZOOM) return;

    const shown = zoom;
    const view = port.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const kept: Detail[] = [];

    // The pages in view that the stretched page leaves soft.
    const wanted: { page: number; box: Region; visible: Region }[] = [];
    for (const [index, page] of (
        Array.from(el.children) as HTMLCanvasElement[]
    ).entries()) {
        const box = drawingBox(page);
        const left = Math.max(box.x, view.left);
        const top = Math.max(box.y, view.top);
        const right = Math.min(box.x + box.width, view.right);
        const bottom = Math.min(box.y + box.height, view.bottom);
        if (right <= left || bottom <= top) continue;
        if (page.width >= box.width * dpr * 0.95) continue;
        const visible = {
            x: left - box.x,
            y: top - box.y,
            width: right - left,
            height: bottom - top,
        };
        const current = details.find(
            (detail) =>
                detail.page === index + 1 &&
                detail.zoom === shown &&
                Math.abs(detail.pageWidth - box.width) < 1 &&
                covers(detail.region, visible),
        );
        if (current) kept.push(current);
        else wanted.push({ page: index + 1, box, visible });
    }
    // The ceiling holds for all the sharp parts together, shared out by how
    // much of each page is in view: two pages on screen at once must not take
    // twice the memory.
    const ceiling = canvasPixelCeiling();
    const inView = wanted.reduce(
        (total, { visible }) => total + visible.width * visible.height,
        0,
    );

    try {
        for (const { page, box, visible } of wanted) {
            const share = (visible.width * visible.height) / inView;
            const region = detailRegion(visible, box, dpr, ceiling * share);
            const doc = await openDetailDocument(src);
            if (token !== detailToken) return;
            const pdfPage = await doc.getPage(page);
            if (token !== detailToken) return;
            const base = pdfPage.getViewport({ scale: 1 });
            const viewport = pdfPage.getViewport({
                scale: (box.width / base.width) * region.scale,
            });
            const canvas = document.createElement('canvas');
            const ctx = canvas.getContext('2d');
            if (!ctx) continue;
            canvas.width = Math.ceil(region.width * region.scale);
            canvas.height = Math.ceil(region.height * region.scale);
            detailTask = pdfPage.render({
                canvas,
                canvasContext: ctx,
                viewport,
                transform: [
                    1,
                    0,
                    0,
                    1,
                    -region.x * region.scale,
                    -region.y * region.scale,
                ],
            });
            try {
                await detailTask.promise;
            } catch (error) {
                dropCanvas(canvas);
                if (token !== detailToken) return;
                throw error;
            }
            if (token !== detailToken) {
                dropCanvas(canvas);
                return;
            }
            // Placed in shares of the layer, which grows with the zoom: the
            // part follows a pinch until it is drawn again.
            const layerBox = layer.getBoundingClientRect();
            canvas.className = 'absolute bg-white';
            canvas.style.left = `${((box.x - layerBox.left + region.x) / layerBox.width) * 100}%`;
            canvas.style.top = `${((box.y - layerBox.top + region.y) / layerBox.height) * 100}%`;
            canvas.style.width = `${(region.width / layerBox.width) * 100}%`;
            canvas.style.height = `${(region.height / layerBox.height) * 100}%`;
            for (const old of details.filter((d) => d.page === page)) {
                dropCanvas(old.canvas);
            }
            details = details.filter((d) => d.page !== page);
            layer.append(canvas);
            const detail = {
                canvas,
                page,
                zoom: shown,
                pageWidth: box.width,
                region,
            };
            details.push(detail);
            kept.push(detail);
        }
    } catch (error) {
        // The stretched page stays: softer, but there. The document is opened
        // again on the next try.
        console.error('Could not draw the zoomed PDF', src, error);
        releaseDetailDocument();
        return;
    } finally {
        if (token === detailToken) detailTask = null;
    }
    // Parts of pages scrolled out of view.
    for (const detail of details) {
        if (!kept.includes(detail)) dropCanvas(detail.canvas);
    }
    details = kept;
}

$effect(() => {
    const shown = zoom;
    if (shown <= MIN_ZOOM) {
        clearDetails();
        releaseDetailDocument();
        return;
    }
    // The parts on screen were drawn for another zoom: they stretch along
    // until they are drawn again.
    cancelDetails();
    scheduleDetails(ZOOM_SETTLE_MS);
});

$effect(() => {
    const port = scroller;
    if (!port) return;
    function onScroll(): void {
        if (zoom > MIN_ZOOM) scheduleDetails(SCROLL_SETTLE_MS);
    }
    port.addEventListener('scroll', onScroll, { passive: true });
    return () => port.removeEventListener('scroll', onScroll);
});

async function renderPdf(el: HTMLDivElement, width: number) {
    stopRender();
    const token = renderToken;
    // Pin the document for the whole render: `url` is reactive, so a navigation
    // mid-render would otherwise have the pages stamped with their successor.
    const src = url;
    const target = Math.min(width || frame?.clientWidth || 640, 2000);

    const adopted = adoptRenderedPages(src, target, el);
    if (adopted) {
        showPages(el, adopted, src, target);
        loading = false;
        failed = false;
        onsettled?.(src);
        return;
    }

    // Nothing to take — the neighbour had not finished rendering, and the
    // document has not been shown recently. Whatever is on screen belongs to
    // another one, and leaving it up under the new one's heading shows the
    // wrong sheet music; drop it and let the skeleton hold the space instead.
    if (renderedUrl !== src) {
        showPages(el, [], null, 0);
    }

    loading = true;
    failed = false;
    progress = undefined;
    // Each document starts a worker of its own. The worker only stops when the
    // loading task is destroyed. The task is destroyed rather than the
    // document, so that the worker also stops when loading fails.
    let loadingTask: PDFDocumentLoadingTask | null = null;
    const canvases: HTMLCanvasElement[] = [];
    let shown = false;
    try {
        const pdfjs = await loadPdfjs();

        // Prefer locally stored bytes (offline / kept-offline pieces); fall back
        // to the network URL. Fresh bytes each render — the buffer is transferred
        // to the worker and detached, so it must never be reused.
        const bytes = await getBytes(src);
        if (token !== renderToken) return;
        // One request for the whole file. With ranges, pdf.js asks for parts
        // of the file while the full download goes on, so the same bytes come
        // twice over a slow link. Production never sees it: the file comes
        // from another origin that does not expose Accept-Ranges.
        loadingTask = pdfjs.getDocument(
            bytes
                ? { data: bytes, ...PDF_ASSETS }
                : { url: src, disableRange: true, ...PDF_ASSETS },
        );
        renderLoading = loadingTask;
        let opened = false;
        loadingTask.onProgress = ({
            loaded,
            total,
        }: {
            loaded: number;
            total: number;
        }) => {
            // A late report must not move the bar back once the document is open.
            if (token !== renderToken || opened) return;
            progress = pdfProgress(downloadedShare(loaded, total), 0, 1);
        };
        const doc = await loadingTask.promise;
        if (token !== renderToken) return;
        opened = true;
        progress = pdfProgress(1, 0, doc.numPages);

        const dpr = window.devicePixelRatio || 1;
        const ceiling = canvasPixelCeiling();

        for (let n = 1; n <= doc.numPages; n++) {
            const pageObj = await doc.getPage(n);
            if (token !== renderToken) return;
            const base = pageObj.getViewport({ scale: 1 });
            const viewport = pageObj.getViewport({
                scale: target / base.width,
            });
            // Rasterise at device resolution, backing off just enough when a
            // page would overrun the ceiling — a wide sheet on a dense screen.
            // The canvas is laid out by `w-full` whatever its pixel size, so
            // the fallback stretches it: a softer page, never a missing one.
            const pixels = viewport.width * viewport.height * dpr * dpr;
            const scale =
                pixels > ceiling ? dpr * Math.sqrt(ceiling / pixels) : dpr;
            const canvas = document.createElement('canvas');
            const ctx = canvas.getContext('2d');
            if (!ctx) continue;
            canvas.width = Math.floor(viewport.width * scale);
            canvas.height = Math.floor(viewport.height * scale);
            // Styled by showPages, once the whole set is known: a rule between
            // pages needs to know which one comes first.
            // Lets another viewer copy this page instead of re-rendering it.
            canvas.dataset.pdfUrl = src;
            canvas.dataset.pdfWidth = String(target);
            canvases.push(canvas);
            renderTask = pageObj.render({
                canvas,
                canvasContext: ctx,
                viewport,
                transform:
                    scale !== 1 ? [scale, 0, 0, scale, 0, 0] : undefined,
            });
            await renderTask.promise;
            if (token !== renderToken) return;
            progress = pdfProgress(1, n, doc.numPages);
        }
        renderTask = null;
        showPages(el, canvases, src, target);
        shown = true;
        loading = false;
        onsettled?.(src);
    } catch (error) {
        if (token === renderToken) {
            // The screen only says the PDF cannot be shown, whatever went
            // wrong: the console is where the cause can be read.
            console.error('Could not render the PDF', src, error);
            failed = true;
            loading = false;
            onsettled?.(src);
        }
    } finally {
        if (token === renderToken) {
            renderTask = null;
            renderLoading = null;
        }
        // Pages never shown, from a render stopped or failed halfway.
        if (!shown) for (const canvas of canvases) dropCanvas(canvas);
        if (loadingTask && !loadingTask.destroyed) {
            loadingTask.destroy().catch((error: unknown) => {
                console.error('Could not stop the PDF worker', src, error);
            });
        }
    }
}

$effect(() => {
    if (!browser || !container || !frame) return;
    void url;
    lastWidth = frame.clientWidth;
    renderPdf(container, lastWidth);
});

// Pages outlive their viewer: a swipe preview panel is unmounted at the end of
// every gesture and the full-screen viewer is torn down when it closes, and
// both are asked for the same document again moments later.
$effect(() => {
    const el = container;
    return () => {
        // A render still running would draw for a viewer that is gone.
        stopRender();
        clearDetails();
        releaseDetailDocument();
        if (!el || !renderedUrl) return;
        retirePages(
            renderedUrl,
            renderedWidth,
            Array.from(el.children) as HTMLCanvasElement[],
        );
    };
});

// Re-render at the new width when the viewport changes (resize, fullscreen…)
// so pages stay crisp instead of being CSS-upscaled.
// The frame is watched rather than the pages, whose width follows the zoom.
$effect(() => {
    if (!browser || !container || !frame) return;
    const el = container;
    const box = frame;
    const observer = new ResizeObserver(() => {
        const width = box.clientWidth;
        if (Math.abs(width - lastWidth) > 40) {
            lastWidth = width;
            renderPdf(el, width);
        } else if (zoom > MIN_ZOOM) {
            scheduleDetails(SCROLL_SETTLE_MS);
        }
    });
    observer.observe(box);
    return () => observer.disconnect();
});
</script>

{#if failed}
	<p class="text-sm text-error-600-400 py-4 px-3">{m.partitions_pdfError()}</p>
{:else if loading && !hasPages}
	<div class="relative overflow-hidden {flush ? '' : 'rounded-lg'}">
		<div class="animate-pulse w-full bg-surface-200-800 aspect-[1/1.414]"></div>
		<div class="absolute inset-x-0 top-0"><LinearProgress value={progress} /></div>
	</div>
{/if}
<!-- No gutter between pages when flush: they are ruled apart instead, so a
     sheet running over two pages reads as one continuous thing.
     The frame comes back from `expanded` up, around the whole set rather
     than each page: that is where the reader keeps a gutter, and a white
     sheet with no edge would just dissolve into the near-white behind it.
     It stays mounted after a failure, so that the next document still
     renders. -->
<div bind:this={frame} class={failed ? 'hidden' : ''}>
	<div class="relative" style:width={zoom > MIN_ZOOM ? `${zoom * 100}%` : undefined}>
		<div
			bind:this={container}
			class={flush
				? 'overflow-hidden expanded:rounded-lg expanded:border expanded:border-surface-200-800'
				: 'space-y-3'}
		></div>
		{#if scroller}
			<div bind:this={detailLayer} class="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden="true"></div>
		{/if}
	</div>
</div>
