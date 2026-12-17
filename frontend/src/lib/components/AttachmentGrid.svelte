<script lang="ts">
import {
    FileText,
    Image as ImageIcon,
    LoaderCircle,
    Music,
} from '@lucide/svelte';
import type { Snippet } from 'svelte';
import { SvelteSet } from 'svelte/reactivity';
import { apiUrl } from '#lib/api.ts';
import type { Attachment } from '#lib/attachments.ts';
import MediaViewer, {
    type ViewerItem,
} from '#lib/components/MediaViewer.svelte';
import { openFile } from '#lib/file-actions.ts';
import { offlineImage } from '#lib/offline/image.ts';
import * as m from '#lib/paraglide/messages.js';
import { Pending } from '#lib/pending.svelte.ts';
import { toaster } from '#lib/toast.ts';

interface Props {
    attachments: Attachment[];
    /** Accessible name for the list. Worth setting where the grid stands alone,
     *  and worth leaving off where what precedes it already says what these
     *  files are — an event's poster and running order under its notes. */
    label?: string;
    /** Tile caption, when the file name is not what the reader goes by. */
    caption?: (att: Attachment) => string;
    /** Takes the click over; return true when handled, false to fall through to
     *  the default open. Lets a caller keep a file in the app — a sheet music
     *  part belongs in the reader, not in whatever the OS hands it to. */
    onopen?: (att: Attachment) => boolean;
    /** Drawn over a tile's thumbnail, in its bottom right corner, or at the end
     *  of a row in a list. */
    badge?: Snippet<[Attachment]>;
    /** Tiles in a grid, or one row per file with a page-shaped thumbnail. A
     *  list reads better where the files are sheet music: the name stays whole
     *  and the page keeps its A4 proportions. */
    layout?: 'grid' | 'list';
    /** A second line under a row's caption, such as a part's own label.
     *  Lists only. */
    detail?: (att: Attachment) => string | null;
    /** The title of the viewer the pictures and PDFs open in: what they are
     *  attached to. */
    viewerTitle?: string;
}

const {
    attachments,
    label,
    caption,
    onopen,
    badge,
    layout = 'grid',
    detail,
    viewerTitle = '',
}: Props = $props();

// Attachments whose thumbnail or picture did not load, by id. A thumbnail is
// drawn when its file is stored, so a PDF has none while the background worker
// is still on it, and never gets one when it turns out to be unrenderable. A
// picture fails offline when it was never kept. Neither is worth announcing:
// the tile falls back to an icon for its kind.
const thumbFailed = new SvelteSet<string>();

function isImage(att: Attachment): boolean {
    return att.content_type?.startsWith('image/') ?? false;
}

/** The file is a PDF. */
function isPdf(att: Attachment): boolean {
    return att.content_type === 'application/pdf';
}

// Pictures and PDFs open in the viewer, one after the other in the order of
// the files. Anything else, a recording say, goes to the device.
const viewable = $derived(attachments.filter((a) => isImage(a) || isPdf(a)));
const viewerItems = $derived<ViewerItem[]>(
    viewable.map((att) => ({
        kind: isPdf(att) ? 'pdf' : 'image',
        src: apiUrl(att.filename),
        alt: att.original_name,
        uploaded: true,
        file: {
            url: apiUrl(att.filename),
            mimeType: att.content_type,
            fileName: att.original_name,
        },
    })),
);
let viewerIndex = $state<number | null>(null);
// The tiles, by attachment, to give the focus back to when the viewer closes.
const tiles: Record<string, HTMLButtonElement> = $state({});

/** Where to draw this file's thumbnail from, or null for the icon instead.
 *
 * Which kinds get one is the API's business now — it is the side that knows
 * what the renderer can draw, and it used to be restated here as a test on the
 * content type that had to be kept in step with it. */
function thumbSrc(att: Attachment): string | null {
    if (thumbFailed.has(att.id)) return null;
    return att.thumbnail_url;
}

/** A file name split so the extension survives truncation: the stem gives way,
 *  the extension never does. No extension, no split. */
function splitName(name: string): { stem: string; ext: string } {
    const match = /^(.+?)(\.[A-Za-z0-9]{1,8})$/.exec(name);
    return match ? { stem: match[1], ext: match[2] } : { stem: name, ext: '' };
}

/** The tile shows the picture or the first page, rather than an icon. */
function drawn(att: Attachment): boolean {
    if (thumbFailed.has(att.id)) return false;
    return isImage(att) || thumbSrc(att) !== null;
}

/** Fall back to the icon, unless the source is merely being swapped.
 *
 * `offlineImage` clears `src` before resolving the next one, which fires an
 * error on an image that is perfectly fine — the same reason the action guards
 * its own load handler that way. */
function onThumbError(event: Event, att: Attachment): void {
    if (!(event.currentTarget as HTMLImageElement).getAttribute('src')) return;
    thumbFailed.add(att.id);
}

/** The files on their way to the device, or to the downloads. */
const opening = new Pending();

/** Pictures and PDFs open in the viewer; anything else goes to whatever
 *  handles it best.
 *
 * A recording is played through, which the OS does better than we would, and
 * on the desktop web, where there is no such handler to hand it to, openFile
 * downloads it. */
async function open(att: Attachment): Promise<void> {
    if (onopen?.(att)) return;
    const shown = viewable.indexOf(att);
    if (shown >= 0) {
        viewerIndex = shown;
        return;
    }
    const url = apiUrl(att.filename);
    try {
        await opening.run(att.id, () =>
            openFile(url, {
                mimeType: att.content_type,
                fileName: att.original_name,
            }),
        );
    } catch {
        toaster.error({ description: m.attachments_openFailed() });
    }
}
</script>

<!-- A veil and a spinner over a file on its way to the device. They show
     after PENDING_DELAY_MS, as PendingSpinner's do: a file that comes at once
     shows nothing. -->
{#snippet openingVeil(att: Attachment, iconSize: number)}
	{#if opening.has(att.id)}
		<span aria-hidden="true" class="opening-veil absolute inset-0 grid place-items-center bg-surface-50-950/70 text-primary-800-200">
			<LoaderCircle size={iconSize} class="animate-spin" />
		</span>
	{/if}
{/snippet}

<!-- What a file shows in its frame: the image itself, its first page, or an
     icon for its kind. Silent to a screen reader: the caption is the button's
     own label, and reading it twice says nothing more than reading it once. -->
{#snippet preview(att: Attachment, iconSize: number)}
	{@const thumb = thumbSrc(att)}
	{#if isImage(att) && !thumbFailed.has(att.id)}
		<img use:offlineImage={apiUrl(att.filename)} onerror={(event) => onThumbError(event, att)} alt="" class="w-full h-full object-cover" />
	{:else if isImage(att)}
		<ImageIcon size={iconSize} class="text-surface-400" />
	{:else if thumb}
		<!-- In a square tile, object-top: a page taller than the tile has to be
		     cropped somewhere, and a part, a programme or a running order puts
		     its title at the head. A list's frame has the page's own proportions
		     and shows it whole. Filling the frame also gives the loading skeleton
		     a box to occupy. -->
		<img
			use:offlineImage={apiUrl(thumb)}
			onerror={(event) => onThumbError(event, att)}
			alt=""
			class="w-full h-full bg-white {layout === 'list' ? 'object-contain' : 'object-cover object-top'}"
		/>
	{:else if att.content_type?.startsWith('audio/')}
		<Music size={iconSize} class="text-surface-400" />
	{:else}
		<FileText size={iconSize} class="text-surface-400" />
	{/if}
{/snippet}

<!-- A file goes by its name, and the extension says what opens it: the stem is
     what gets cut. A part's caption is its desk. -->
{#snippet name(att: Attachment, text: string, classes: string)}
	{#if text === att.original_name}
		{@const parts = splitName(text)}
		<span class="flex min-w-0 {classes}">
			<span class="truncate">{parts.stem}</span><span class="shrink-0">{parts.ext}</span>
		</span>
	{:else}
		<span class="block truncate {classes}">{text}</span>
	{/if}
{/snippet}

{#if layout === 'list'}
	<ul aria-label={label} class="divide-y divide-surface-200-800">
		{#each attachments as att (att.id)}
			{@const text = caption?.(att) ?? att.original_name}
			{@const sub = detail?.(att) ?? null}
			<li>
				<!-- Named outright, for the same reason as a tile below, with the
				     second line: two parts for one desk can differ by it. -->
				<button
					type="button"
					aria-label={sub ? `${text}, ${sub}` : text}
					bind:this={tiles[att.id]}
					onclick={() => open(att)}
					aria-busy={opening.has(att.id) || undefined}
					class="group relative row-press flex w-full items-center gap-3 rounded-lg px-1 py-2 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-700-300"
				>
					<span class="relative grid w-12 shrink-0 aspect-[1/1.414] place-items-center overflow-hidden rounded border border-surface-200-800 bg-surface-100-900 transition-colors group-hover:border-primary-500">
						{@render preview(att, 20)}
						{@render openingVeil(att, 20)}
					</span>
					<span class="min-w-0 flex-1">
						{@render name(att, text, 'text-sm font-medium')}
						{#if sub}
							<span class="block truncate text-xs text-surface-600-400">{sub}</span>
						{/if}
					</span>
					{#if badge}
						<span class="flex shrink-0 gap-1">{@render badge(att)}</span>
					{/if}
				</button>
			</li>
		{/each}
	</ul>
{:else}
	<!-- auto-fill, not a breakpoint: this renders in the detail pane, whose width
	     does not follow the window's — it is narrower at 840px, where the pane
	     appears beside the nav rail and the master list, than just below it. -->
	<ul aria-label={label} class="grid gap-3 grid-cols-[repeat(auto-fill,minmax(7rem,1fr))]">
		{#each attachments as att (att.id)}
			{@const text = caption?.(att) ?? att.original_name}
			<li>
				<!-- Named outright: the caption below is split in two for display, and
				     a browser names a button from flex items as separate blocks, with
				     a space between the stem and its extension. -->
				<button
					type="button"
					aria-label={text}
					bind:this={tiles[att.id]}
					onclick={() => open(att)}
					aria-busy={opening.has(att.id) || undefined}
					class="group relative row-press w-full space-y-1 rounded-lg text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-700-300"
				>
					<span class="relative grid aspect-square place-items-center overflow-hidden rounded-lg border border-surface-200-800 bg-surface-100-900 transition-colors group-hover:border-primary-500">
						{@render preview(att, 28)}
						{@render openingVeil(att, 28)}
						{#if badge}
							<span class="absolute right-1.5 bottom-1.5 flex gap-1">{@render badge(att)}</span>
						{/if}
					</span>
					<!-- A picture or a page shows what the file is, and its name is
					     often a camera's or a scanner's. The name shows only beside
					     an icon, where nothing else tells two files apart. -->
					{#if !drawn(att)}
						{@render name(att, text, 'text-xs text-surface-400')}
					{/if}
				</button>
			</li>
		{/each}
	</ul>
{/if}

<MediaViewer
	items={viewerItems}
	bind:index={viewerIndex}
	thumbnail={(i) => tiles[viewable[i]?.id] ?? null}
	title={viewerTitle}
/>

<style>
	/* The delay is PENDING_DELAY_MS: change both together. */
	.opening-veil {
		animation: opening-fade 150ms ease-out 200ms both;
	}

	@keyframes opening-fade {
		from {
			opacity: 0;
		}
		to {
			opacity: 1;
		}
	}
</style>
