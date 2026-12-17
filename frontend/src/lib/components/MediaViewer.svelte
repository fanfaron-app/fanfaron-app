<script lang="ts" module>
/** One picture or PDF of the viewer. */
export interface ViewerItem {
    kind: 'image' | 'pdf';
    /** The full-size file. */
    src: string;
    /** What a picture shows, or the file's name, for a screen reader. */
    alt: string;
    /** An uploaded file, kept for offline use. A picture of the website
     *  itself is loaded as it is. */
    uploaded?: boolean;
    /** The bar's title for this item, when it has its own. */
    title?: string;
    /** A caption under the item. */
    text?: string;
    /** The file the open button hands to the device, or downloads. */
    file?: { url: string; mimeType: string; fileName: string };
}
</script>

<script lang="ts">
import { Capacitor } from '@capacitor/core';
import {
    ChevronLeft,
    ChevronRight,
    Download,
    ExternalLink,
    X,
} from '@lucide/svelte';
import { Dialog, Portal } from '@skeletonlabs/skeleton-svelte';
import { dragToScroll } from '#lib/actions/dragToScroll.ts';
import { zoomGestures } from '#lib/actions/zoomGestures.ts';
import { closeOnBack } from '#lib/close-on-back.svelte.ts';
import PdfViewer from '#lib/components/PdfViewer.svelte';
import PendingSpinner from '#lib/components/PendingSpinner.svelte';
import ZoomControls from '#lib/components/ZoomControls.svelte';
import { openFile } from '#lib/file-actions.ts';
import { Pending } from '#lib/pending.svelte.ts';
import { offlineImage } from '#lib/offline/image.ts';
import * as m from '#lib/paraglide/messages.js';
import { SheetZoom } from '#lib/sheet-zoom.svelte.ts';
import { toaster } from '#lib/toast.ts';

// Pictures and PDFs one at a time, full screen, from the one that was
// clicked. The arrows, the arrow keys and a swipe go from one to the next,
// round and round. A pinch, a double tap, Ctrl + wheel or the buttons zoom.
// Closing gives the focus back to the thumbnail of the item shown last, not of
// the one that opened the view.
interface Props {
    items: ViewerItem[];
    /** The item shown, or null while the view is closed. */
    index: number | null;
    /** The thumbnail that gets the focus back when the view closes. */
    thumbnail: (index: number) => HTMLElement | null;
    /** The bar's title for the items that have none of their own. */
    title?: string;
}

let { items, index = $bindable(), thumbnail, title = '' }: Props = $props();

const item = $derived(index === null ? null : (items[index] ?? null));
const several = $derived(items.length > 1);

// The item shown last. `index` is already null by the time the dialog asks
// where the focus goes back.
let shownLast = 0;
$effect(() => {
    if (index !== null) shownLast = index;
});

// A list that got shorter, a file deleted meanwhile say, may leave nothing at
// the place shown: the view closes rather than stay blank.
$effect(() => {
    if (index !== null && index >= items.length) index = null;
});

// A picture fits the screen, then grows with the zoom. Its size is worked out
// from the space and the picture's own size, since a zoomed picture has to be
// larger than the space to be scrolled around. The space is measured to the
// fraction of a pixel, and the picture rounded down, so that a picture that
// fits never shows a scroll bar.
let portRect = $state<DOMRectReadOnly | undefined>();
let imageSize = $state<{ width: number; height: number } | null>(null);
let imageFailed = $state(false);
const imageFit = $derived.by(() => {
    if (!imageSize || !portRect?.width || !portRect.height) return null;
    const fit = Math.min(
        portRect.width / imageSize.width,
        portRect.height / imageSize.height,
    );
    return { width: imageSize.width * fit, height: imageSize.height * fit };
});

/** The picture's size at a zoom. */
function imageAt(level: number): { width: number; height: number } | null {
    if (!imageFit) return null;
    return {
        width: Math.floor(imageFit.width * level),
        height: Math.floor(imageFit.height * level),
    };
}

const zoom = new SheetZoom({ enabled: () => item !== null, offset: centring });
const imageBox = $derived(imageAt(zoom.level));

// A PDF reads at the width of a page of text on a computer, and at the width
// of the screen on a phone. Zoomed, it grows from the middle.
const PDF_COLUMN = 768;
let laneWidth = $state(0);
const pdfColumn = $derived(Math.min(laneWidth, PDF_COLUMN));

/** The space on the left of a PDF column narrower than the lane. */
function pdfMargin(level: number): number {
    return Math.max(0, (laneWidth - pdfColumn * level) / 2);
}

/** The space that centres the item while it is smaller than the screen, at a
 *  zoom: the zoom keeps the point under the fingers in place with it. */
function centring(level: number): { x: number; y: number } {
    if (item?.kind === 'pdf') return { x: pdfMargin(level), y: 0 };
    const box = imageAt(level);
    if (!box || !portRect) return { x: 0, y: 0 };
    return {
        x: Math.max(0, (portRect.width - box.width) / 2),
        y: Math.max(0, (portRect.height - box.height) / 2),
    };
}


// Each item opens at the width of the screen, from its top. Keyed on the file
// rather than the item: the page behind may hand over the same items again,
// and a picture already loaded would not say its size a second time.
const shownSrc = $derived(item?.src ?? null);
$effect.pre(() => {
    void shownSrc;
    zoom.clear();
    imageSize = null;
    imageFailed = false;
});
$effect(() => {
    void shownSrc;
    zoom.scroller?.scrollTo({ top: 0, left: 0 });
});

/** Show the item `step` places away, round and round. */
function move(step: number) {
    if (index === null || !several) return;
    index = (index + step + items.length) % items.length;
}

/** The zoom keys, then the arrow keys to the previous or the next item. */
function onkeydown(event: KeyboardEvent) {
    if (zoom.handleKey(event)) return;
    if (event.key === 'ArrowLeft') move(-1);
    else if (event.key === 'ArrowRight') move(1);
    else return;
    event.preventDefault();
}

// A swipe: one finger that moves sideways more than up or down, far enough.
// Up and down stay with the browser (`touch-pan-y` below). A second finger
// makes it a pinch, and a zoomed item is moved around rather than left.
const SWIPE = 50;
let start: { x: number; y: number } | null = null;
let fingers = 0;

/** A finger or a pen starts a possible swipe, unless another one is down. */
function onpointerdown(event: PointerEvent) {
    if (event.pointerType === 'mouse') return;
    fingers++;
    start =
        fingers === 1 && !zoom.zoomed
            ? { x: event.clientX, y: event.clientY }
            : null;
}

/** A swipe to the left shows the next item, to the right the previous. */
function onpointerup(event: PointerEvent) {
    if (event.pointerType === 'mouse') return;
    fingers = Math.max(0, fingers - 1);
    if (!start) return;
    const dx = event.clientX - start.x;
    const dy = event.clientY - start.y;
    start = null;
    if (zoom.zoomed) return;
    if (Math.abs(dx) > SWIPE && Math.abs(dx) > Math.abs(dy)) {
        move(dx < 0 ? 1 : -1);
    }
}

/** The browser took the finger over. */
function onpointercancel(event: PointerEvent) {
    if (event.pointerType === 'mouse') return;
    fingers = Math.max(0, fingers - 1);
    start = null;
}

/** The picture has loaded: its own size is known. */
function onImageLoad(event: Event) {
    const img = event.currentTarget as HTMLImageElement;
    if (img.naturalWidth && img.naturalHeight) {
        imageSize = { width: img.naturalWidth, height: img.naturalHeight };
    }
}

/** The picture could not be shown. `offlineImage` clears `src` before it sets
 *  the next one, which fires an error on a picture that is fine. */
function onImageError(event: Event) {
    if (!(event.currentTarget as HTMLImageElement).getAttribute('src')) return;
    imageFailed = true;
}

// The way to the file itself: an app of the device opens it, or a computer
// downloads it to print or keep.
const isNative = Capacitor.isNativePlatform();
const FileActionIcon = isNative ? ExternalLink : Download;
const fileActionLabel = isNative ? m.partitions_open() : m.common_download();

/** The files on their way to the device, by URL: the button of the file
 *  shown waits while its own is. */
const openingFiles = new Pending();
const openingFile = $derived(!!item?.file && openingFiles.has(item.file.url));

/** Hand the file shown to the device, or download it. */
async function openShown() {
    const file = item?.file;
    if (!file) return;
    try {
        await openingFiles.run(file.url, () =>
            openFile(file.url, {
                mimeType: file.mimeType,
                fileName: file.fileName,
            }),
        );
    } catch {
        toaster.error({ description: m.attachments_openFailed() });
    }
}

// Back closes the view, as it does a photo shown full screen.
closeOnBack(
    () => index !== null,
    () => {
        index = null;
    },
);

const BAR_BUTTON = 'text-white hover:bg-white/10';
</script>

<!-- The button to the previous item (-1) or to the next one (1). -->
{#snippet arrow(step: -1 | 1, extraClass: string)}
	<button type="button" class="btn-icon size-12 shrink-0 text-white hover:bg-white/10 {extraClass}" aria-label={step < 0 ? m.common_previous() : m.common_next()} onclick={() => move(step)}>
		{#if step < 0}
			<ChevronLeft size={28} />
		{:else}
			<ChevronRight size={28} />
		{/if}
	</button>
{/snippet}

<Dialog
	open={index !== null}
	onOpenChange={(details) => {
		if (!details.open) index = null;
	}}
	finalFocusEl={() => thumbnail(shownLast)}
>
	<Portal>
		<Dialog.Positioner class="fixed inset-0 z-[60]">
			<Dialog.Content class="size-full bg-black text-white flex flex-col pt-[var(--sai-top)] pb-[var(--sai-bottom)]" {onkeydown} data-media-viewer>
				{#if item && index !== null}
					<div class="flex items-center gap-2 h-16 px-2 shrink-0">
						<Dialog.CloseTrigger class="btn-icon text-white hover:bg-white/10" aria-label={m.common_close()}>
							<X size={22} />
						</Dialog.CloseTrigger>
						<Dialog.Title role="heading" aria-level={2} class="flex-1 min-w-0 text-lg font-semibold truncate">{item.title ?? title}</Dialog.Title>
						<ZoomControls {zoom} tint={BAR_BUTTON} />
						{#if item.file}
							<button type="button" class="btn-icon shrink-0 {BAR_BUTTON}" aria-label={fileActionLabel} aria-busy={openingFile || undefined} onclick={openShown}>
								<PendingSpinner pending={openingFile} size={20}><FileActionIcon size={20} /></PendingSpinner>
							</button>
						{/if}
						{#if several}
							<span aria-live="polite" class="px-2 text-sm text-white/80 tabular-nums" data-viewer-position>{m.viewer_position({ index: index + 1, count: items.length })}</span>
						{/if}
					</div>
					<!-- On a phone the arrows go down beside the caption, so that the
					     item takes the whole width. -->
					<div class="flex flex-1 min-h-0 items-center medium:gap-4 medium:px-4">
						{#if several}
							{@render arrow(-1, 'hidden medium:inline-flex')}
						{/if}
						<!-- The swipe is a shortcut for the buttons beside it, which
						     keyboards and screen readers use. -->
						<!-- svelte-ignore a11y_no_static_element_interactions -->
						<div
							bind:this={zoom.scroller}
							bind:contentRect={portRect}
							class="h-full min-w-0 flex-1 overflow-auto {zoom.zoomed ? 'cursor-grab select-none data-dragging:cursor-grabbing' : 'touch-pan-y'} {item.kind === 'pdf' ? 'expanded:p-6' : ''}"
							use:zoomGestures={zoom.gestures}
							use:dragToScroll={{ enabled: zoom.zoomed }}
							{onpointerdown}
							{onpointerup}
							{onpointercancel}
						>
							{#if item.kind === 'pdf'}
								<!-- The lane is the width of the space. The pages keep to a
								     column in it, centred while smaller than the lane. -->
								<div bind:clientWidth={laneWidth}>
									<div style:width="{pdfColumn}px" style:margin-left="{pdfMargin(zoom.level)}px">
										<!-- Drawn once the lane is measured: the pages are drawn at
										     the column's width. -->
										{#if pdfColumn > 0}
											<PdfViewer url={item.src} flush zoom={zoom.level} scroller={zoom.scroller} />
										{/if}
									</div>
								</div>
							{:else}
								<!-- Centred while smaller than the space, scrolled around once
								     larger. -->
								<div
									class="grid min-h-full min-w-full place-items-center"
									style:width={imageBox ? `${imageBox.width}px` : undefined}
									style:height={imageBox ? `${imageBox.height}px` : undefined}
								>
									{#if imageFailed}
										<p class="px-4 text-center text-white/80">{m.attachments_openFailed()}</p>
									{:else if item.uploaded}
										<img use:offlineImage={item.src} alt={item.alt} onload={onImageLoad} onerror={onImageError} style:width={imageBox ? `${imageBox.width}px` : undefined} style:height={imageBox ? `${imageBox.height}px` : undefined} class="max-w-none {imageBox ? '' : 'invisible'}" data-viewer-image />
									{:else}
										<img src={item.src} alt={item.alt} onload={onImageLoad} onerror={onImageError} style:width={imageBox ? `${imageBox.width}px` : undefined} style:height={imageBox ? `${imageBox.height}px` : undefined} class="max-w-none {imageBox ? '' : 'invisible'}" data-viewer-image />
									{/if}
								</div>
							{/if}
						</div>
						{#if several}
							{@render arrow(1, 'hidden medium:inline-flex')}
						{/if}
					</div>
					{#if item.text || several}
						<div class="flex shrink-0 items-center gap-2 px-2 py-2 medium:px-4 medium:py-4 {item.text ? '' : 'medium:hidden'}">
							{#if several}
								{@render arrow(-1, 'medium:hidden')}
							{/if}
							<p class="flex-1 text-center text-white/80">{item.text ?? ''}</p>
							{#if several}
								{@render arrow(1, 'medium:hidden')}
							{/if}
						</div>
					{/if}
				{/if}
			</Dialog.Content>
		</Dialog.Positioner>
	</Portal>
</Dialog>
