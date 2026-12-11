<script lang="ts">
import { ZoomIn, ZoomOut } from '@lucide/svelte';
import { Slider } from '@skeletonlabs/skeleton-svelte';
import { untrack } from 'svelte';
import Cropper from 'svelte-easy-crop';
import Sheet from '#lib/components/Sheet.svelte';
import {
    type CropKind,
    clampOffset,
    cropArea,
    cropSide,
    drawPlan,
    outputSide,
    type Point,
    type Size,
    zoomRange,
} from '#lib/image-crop.ts';
import { DEFAULT_QUALITY, renameTo } from '#lib/image-downscale.ts';
import * as m from '#lib/paraglide/messages.js';
import { getLocale } from '#lib/paraglide/runtime.js';

/** Crop a picture to the round avatar or logo, in a sheet, before it is
 *  saved. The picture is dragged, pinched or scrolled into place, or moved
 *  with the arrow keys. */

interface Props {
    /** The picture to crop. The sheet is open while there is one. */
    file: File | null;
    kind: CropKind;
    /** Longest edge of the square kept. */
    maxEdge: number;
    /** The square kept, with `cropped` set. Or the picture itself when the
     *  browser cannot read it: the server judges it then, as before cropping
     *  existed. */
    onDone: (file: File, cropped: boolean) => void;
    onCancel: () => void;
    /** Take the photo again, for a photo taken in the page. */
    onRetake?: () => void;
}

let { file, kind, maxEdge, onDone, onCancel, onRetake }: Props = $props();

const uid = $props.id();

/** How far an arrow key moves the picture, in screen pixels. */
const KEY_STEP = 10;
/** How much a key zooms in or out. */
const KEY_ZOOM = 1.1;
/** Share of the starting zoom that a wheel notch adds or takes away. The
 *  library's wheel zoom is a sum, so it is scaled to the picture's zoom. */
const WHEEL_SHARE = 0.4;
/** How close to a limit the zoom counts as there, for the buttons. */
const ZOOM_SLACK = 1.001;

let open = $state(false);
let picture = $state.raw<ImageBitmap | null>(null);
let url = $state('');
/** The side of the square stage, once laid out. */
let stage = $state(0);
let offset = $state<Point>({ x: 0, y: 0 });
let zoom = $state(1);
/** Whether the square is being encoded: Done waits for it. */
let encoding = $state(false);
let stageEl = $state<HTMLDivElement>();

const size = $derived<Size | null>(
    picture ? { width: picture.width, height: picture.height } : null,
);
const range = $derived(size && stage ? zoomRange(kind, size, stage) : null);
const side = $derived(cropSide(stage));

// Read the picture as it comes: its size sets the zoom, and it is drawn
// from at the end. A picture the browser cannot decode goes on as it is.
$effect(() => {
    const current = file;
    if (!current) return;
    let live = true;
    const shown = URL.createObjectURL(current);
    url = shown;
    open = true;
    createImageBitmap(current, { imageOrientation: 'from-image' }).then(
        (bitmap) => {
            if (live) picture = bitmap;
            else bitmap.close();
        },
        () => {
            if (live) finish(current, false);
        },
    );
    return () => {
        live = false;
        URL.revokeObjectURL(shown);
        picture?.close();
        picture = null;
    };
});

// Start centred, at the zoom of the kind, once the picture and the stage
// are both known. When the stage is resized later (a turned phone, a sheet
// that becomes a dialog), keep the same framing at the new size.
let framed: { stage: number; start: number } | null = null;
$effect.pre(() => {
    if (!range) {
        framed = null;
        return;
    }
    const before = framed;
    const now = { stage, start: range.start };
    framed = now;
    untrack(() => {
        if (!before) {
            offset = { x: 0, y: 0 };
            zoom = now.start;
        } else if (before.stage !== now.stage) {
            const grown = now.stage / before.stage;
            zoom = (zoom / before.start) * now.start;
            offset = { x: offset.x * grown, y: offset.y * grown };
        }
    });
});

// Hold the picture in place as it is dragged or zoomed.
$effect.pre(() => {
    if (!size || !stage) return;
    const held = clampOffset(offset, size, stage, zoom);
    if (held.x !== offset.x || held.y !== offset.y) offset = held;
});

/** The zoom from the start, as the slider reads it: in powers of two, so
 *  that each doubling takes the same length of track. */
function sliderValue(value: number): number {
    return range ? Math.log2(value / range.start) : 0;
}

/** The zoom a slider value stands for. */
function fromSlider(value: number): number {
    return range ? range.start * 2 ** value : zoom;
}

/** One slider step of the buttons: a factor of √2. */
const BUTTON_STEP = 0.5;

/** Zoom in or out by one button step, within the range. */
function zoomBy(direction: 1 | -1) {
    if (!range) return;
    const next = fromSlider(sliderValue(zoom) + direction * BUTTON_STEP);
    zoom = Math.min(range.max, Math.max(range.min, next));
}

/** The zoom from the start, read out as "×1.5". */
function zoomText(value: number): string {
    const factor = new Intl.NumberFormat(getLocale(), {
        maximumFractionDigits: 1,
    }).format(2 ** value);
    return `×${factor}`;
}

/** Where the stage was last measured by the library. */
let measured = '';

/** Have the library measure its frame again before a gesture, if it moved.
 *  It measures it only when the picture loads and when the window is
 *  resized, and the sheet may still have been sliding in then: a pinch
 *  would zoom around the wrong point. */
function remeasure() {
    if (!stageEl) return;
    const { left, top, width } = stageEl.getBoundingClientRect();
    const where = `${left} ${top} ${width}`;
    if (where === measured) return;
    measured = where;
    window.dispatchEvent(new Event('resize'));
}

/** Close, and hand over what was kept. */
function finish(kept: File, cropped: boolean) {
    open = false;
    onDone(kept, cropped);
}

/** Draw the square inside the circle, and hand it over. */
async function done() {
    const source = file;
    if (!source || !picture || !size || encoding) return;
    encoding = true;
    const area = cropArea(size, stage, offset, zoom);
    const length = outputSide(area, maxEdge);
    const plan = drawPlan(area, size, length);
    const canvas = document.createElement('canvas');
    canvas.width = length;
    canvas.height = length;
    canvas
        .getContext('2d')
        ?.drawImage(
            picture,
            plan.sx,
            plan.sy,
            plan.sw,
            plan.sh,
            plan.dx,
            plan.dy,
            plan.dw,
            plan.dh,
        );
    // WebP keeps a logo's transparent edges. A browser that cannot encode it
    // gives a PNG, and the name follows the type that came out.
    const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob(resolve, 'image/webp', DEFAULT_QUALITY),
    );
    encoding = false;
    // Cancelled while encoding, or another picture came meanwhile.
    if (!open || file !== source) return;
    if (!blob) {
        finish(source, false);
        return;
    }
    finish(
        new File([blob], renameTo(source.name, blob.type), {
            type: blob.type,
        }),
        true,
    );
}

/** Close, and take the photo again. */
function retake() {
    open = false;
    onRetake?.();
}

/** Close without keeping anything. */
function cancel() {
    open = false;
    onCancel();
}

/** Move or zoom the picture from the keyboard. */
function onkeydown(event: KeyboardEvent) {
    // The browser's own shortcuts, such as Ctrl and + to zoom the page.
    if (!range || event.ctrlKey || event.metaKey || event.altKey) return;
    const moves: Record<string, Point> = {
        ArrowLeft: { x: -KEY_STEP, y: 0 },
        ArrowRight: { x: KEY_STEP, y: 0 },
        ArrowUp: { x: 0, y: -KEY_STEP },
        ArrowDown: { x: 0, y: KEY_STEP },
    };
    const move = moves[event.key];
    if (move) {
        offset = { x: offset.x + move.x, y: offset.y + move.y };
    } else if (event.key === '+' || event.key === '=') {
        zoom = Math.min(range.max, zoom * KEY_ZOOM);
    } else if (event.key === '-') {
        zoom = Math.max(range.min, zoom / KEY_ZOOM);
    } else {
        return;
    }
    event.preventDefault();
}
</script>

<Sheet bind:open title={kind === 'logo' ? m.avatar_cropLogo() : m.avatar_cropPhoto()} width="sm" onclose={onCancel}>
	<div class="flex flex-col gap-4 py-2">
		<!-- The arrow keys move the picture, as a drag does, so the stage takes the focus. -->
		<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
		<div bind:this={stageEl} bind:clientWidth={stage} ontouchstartcapture={remeasure} onmousedowncapture={remeasure} onwheelcapture={remeasure} class="relative aspect-square w-full overflow-hidden rounded-container bg-surface-200-800 focus-visible:outline-2 focus-visible:outline-primary-700-300" role="application" aria-label={m.avatar_cropArea()} aria-describedby="{uid}-hint" tabindex="0" {onkeydown}>
			{#if range && url}
				<Cropper image={url} bind:crop={offset} bind:zoom minZoom={range.min} maxZoom={range.max} aspect={1} cropShape="round" showGrid={false} restrictPosition={false} cropSize={{ width: side, height: side }} zoomSpeed={range.start * WHEEL_SHARE} />
			{/if}
		</div>
		<p id="{uid}-hint" class="sr-only">{m.avatar_cropHint()}</p>
		{#if range}
			<div class="flex items-center gap-1 text-surface-600-400">
				<button type="button" class="btn-icon size-12 shrink-0 hover:preset-tonal disabled:opacity-30" aria-label={m.avatar_zoomOut()} disabled={zoom <= range.min * ZOOM_SLACK} onclick={() => zoomBy(-1)}>
					<ZoomOut size={20} />
				</button>
				<Slider class="flex-1" value={[sliderValue(zoom)]} onValueChange={(details) => (zoom = fromSlider(details.value[0]))} min={sliderValue(range.min)} max={sliderValue(range.max)} step={0.01} largeStep={BUTTON_STEP} aria-label={[m.avatar_zoom()]} getAriaValueText={(details) => zoomText(details.value)}>
					<Slider.Control>
						<Slider.Track>
							<Slider.Range />
						</Slider.Track>
						<Slider.Thumb index={0}>
							<Slider.HiddenInput />
						</Slider.Thumb>
					</Slider.Control>
				</Slider>
				<button type="button" class="btn-icon size-12 shrink-0 hover:preset-tonal disabled:opacity-30" aria-label={m.avatar_zoomIn()} disabled={zoom >= range.max / ZOOM_SLACK} onclick={() => zoomBy(1)}>
					<ZoomIn size={20} />
				</button>
			</div>
		{/if}
	</div>

	{#snippet footer()}
		<div class="flex flex-wrap justify-end gap-2">
			<button type="button" class="btn preset-tonal" onclick={cancel}>{m.common_cancel()}</button>
			{#if onRetake}
				<button type="button" class="btn preset-tonal" onclick={retake}>{m.avatar_retake()}</button>
			{/if}
			<button type="button" class="btn preset-filled-primary-500" disabled={!range || encoding} onclick={() => void done()}>{m.common_done()}</button>
		</div>
	{/snippet}
</Sheet>
