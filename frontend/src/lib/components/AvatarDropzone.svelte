<script lang="ts">
import { Camera, ImagePlus, Images, Pencil, X } from '@lucide/svelte';
import { FileUpload, useFileUpload } from '@skeletonlabs/skeleton-svelte';
import { MediaQuery } from 'svelte/reactivity';
import { isNativeApp, pickNativePhoto } from '#lib/avatar-photo.ts';
import AvatarCamera from '#lib/components/AvatarCamera.svelte';
import ImageCrop from '#lib/components/ImageCrop.svelte';
import PendingSpinner from '#lib/components/PendingSpinner.svelte';
import PickerSheet from '#lib/components/PickerSheet.svelte';
import UploadOverlay from '#lib/components/UploadOverlay.svelte';
import { formatBytes } from '#lib/format.ts';
import type { CropKind } from '#lib/image-crop.ts';
import { downscaleImage, MAX_EDGE } from '#lib/image-downscale.ts';
import { offlineImage } from '#lib/offline/image.ts';
import * as m from '#lib/paraglide/messages.js';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';

interface Props {
    src: string | null;
    alt: string;
    accept?: string | string[];
    maxFileSize?: number;
    disabled?: boolean;
    size?: string;
    class?: string;
    removeLabel?: string;
    /** Longest edge kept when a file is picked, from MAX_EDGE. */
    imageMaxEdge?: number;
    /** Upload state owned by the parent, drawn over the image. Unlike the file
     *  dropzone, there is nowhere outside the circle to put it. */
    tracker?: UploadTracker;
    onFile: (file: File) => void;
    /** Take the picture away. When it returns a promise, the remove button
     *  turns into a spinner and the picture stays put until it settles. */
    onRemove?: () => void | Promise<void>;
    /** Offer to take a photo as well as to pick a file. Under a finger, a tap
     *  asks which; the app asks in the system's own sheet. A mouse gets the
     *  same choice when the computer has a camera, and picks a file straight
     *  away otherwise. */
    camera?: boolean;
    /** What the picture is for. It is cropped to the circle before it is
     *  kept: an avatar starts filling it, a logo starts whole inside it. */
    kind?: CropKind;
}

let {
    src,
    alt,
    accept = 'image/jpeg,image/png,image/webp',
    maxFileSize,
    disabled = false,
    size = 'w-16 h-16',
    class: className = '',
    removeLabel,
    imageMaxEdge,
    tracker,
    onFile,
    onRemove,
    camera = false,
    kind = 'avatar',
}: Props = $props();

const native = isNativeApp();
const coarse = new MediaQuery('(pointer: coarse)');
/** Whether the computer has a camera, for a mouse. Under a finger, the
 *  phone's own camera app is asked for through a file field instead. */
let webcam = $state(false);
$effect(() => {
    const devices = navigator.mediaDevices;
    if (!camera || native || coarse.current || !devices?.enumerateDevices) {
        return;
    }
    let live = true;
    /** Note whether the computer lists a camera. */
    const look = async () => {
        const found = await devices.enumerateDevices().catch(() => []);
        if (live) webcam = found.some((d) => d.kind === 'videoinput');
    };
    void look();
    devices.addEventListener('devicechange', look);
    return () => {
        live = false;
        devices.removeEventListener('devicechange', look);
    };
});
/** Whether a tap asks where the picture comes from. */
const asks = $derived(camera && (native || coarse.current || webcam));
let sheetOpen = $state(false);
let cameraOpen = $state(false);
/** Wraps the avatar's circle. On a wide window the choice opens under the
 *  circle, and the focus goes back to it on closing. */
let zone = $state<HTMLElement>();
let cameraInput = $state<HTMLInputElement>();
/** A native choice is open: a second tap must not open another. */
let picking = $state(false);

/** Ask where the picture comes from: the system's sheet in the app, ours on
 *  the web. */
async function choose() {
    if (busy || picking) return;
    if (!native) {
        sheetOpen = true;
        return;
    }
    picking = true;
    rejectError = '';
    try {
        const file = await pickNativePhoto();
        if (file) checked(file);
    } catch {
        rejectError = m.avatar_photoFailed();
    } finally {
        picking = false;
    }
}

/** Take a file from the camera or the gallery, if it is of a type the field
 *  accepts, as the dropzone itself checks a dropped one. */
function checked(file: File, fromWebcam = false) {
    if (!acceptList.includes(file.type)) {
        rejectError = m.fileDropzone_invalidType();
        return;
    }
    accepted(file, fromWebcam);
}

/** Take the photo again from the crop: back to the computer's camera. */
function retakePhoto() {
    cropping = null;
    cameraOpen = true;
}

/** Open the camera: the phone's camera app through a file field that asks
 *  for it, the computer's in a dialog of ours. */
function takePhoto() {
    sheetOpen = false;
    if (coarse.current) cameraInput?.click();
    else cameraOpen = true;
}

/** Pick a file, as a tap did before. */
function choosePicture() {
    sheetOpen = false;
    fileUpload().openFilePicker();
}

/** Where the picture comes from, as the web choice offers it. */
const sources = [
    { id: 'camera', label: m.avatar_takePhoto(), icon: Camera },
    { id: 'gallery', label: m.avatar_choosePicture(), icon: Images },
];

/** Follow the source picked in the web choice. */
function picked(id: string) {
    if (id === 'camera') takePhoto();
    else choosePicture();
}

/** Take the photo the camera field returned. */
function cameraPicked(event: Event) {
    const input = event.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (file) checked(file);
}

/** Open the choice from the keyboard too, as the dropzone itself would. */
function chooseFromKey(event: KeyboardEvent) {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    void choose();
}

let rejectError = $state('');
const preparing = new UploadTracker();

/** Whether the picture is on its way out. */
let removing = $state(false);

const busy = $derived(
    disabled ||
        removing ||
        preparing.phase !== 'idle' ||
        tracker?.visible === true,
);

/** Take the picture away, once, and wait for it when the parent says to. */
async function remove() {
    if (busy) return;
    const result = onRemove?.();
    if (!(result instanceof Promise)) return;
    removing = true;
    try {
        await result;
    } finally {
        removing = false;
    }
}

// Preparing runs first and hands over to the parent's upload, so at most one
// of the two ever has anything to show.
const shown = $derived(preparing.phase !== 'idle' ? preparing : tracker);

const uid = $props.id();

const acceptList = $derived(
    typeof accept === 'string'
        ? accept.split(',').map((s) => s.trim())
        : accept,
);

// A picked-file preview is a local blob:/data: URL — show it directly. A stored
// avatar/logo is a remote URL and goes through offlineImage (cache + no
// stale-image flash when it changes on a reused node).
const isRemote = $derived(
    !!src && !src.startsWith('blob:') && !src.startsWith('data:'),
);

/** The picture being cropped, whatever its source. */
let cropping = $state<File | null>(null);
/** Whether it was taken in the page, and can be taken again. */
let croppingWebcam = $state(false);

/** Crop a picture first: every source leads here. */
function accepted(file: File, fromWebcam = false) {
    rejectError = '';
    croppingWebcam = fromWebcam;
    cropping = file;
}

/** Prepare what the crop kept. A cropped square is already small and
 *  encoded: only a picture the crop could not read is shrunk. */
function cropped(file: File, isCropped: boolean) {
    cropping = null;
    void prepare(file, !isCropped);
}

/** Shrink first, then judge the size — a phone photo only fits once reduced. */
async function prepare(file: File, shrink: boolean) {
    preparing.prepare();
    try {
        const prepared =
            shrink && imageMaxEdge
                ? await downscaleImage(file, imageMaxEdge)
                : file;
        if (maxFileSize !== undefined && prepared.size > maxFileSize) {
            rejectError = m.fileDropzone_tooLarge({
                size: formatBytes(maxFileSize),
            });
            return;
        }
        onFile(prepared);
    } finally {
        preparing.reset();
    }
}

const fileUpload = useFileUpload(() => ({
    id: uid,
    accept: acceptList,
    maxFiles: 1,
    disabled: busy,
    onFileAccept: (details) => {
        const file = details.files[0];
        if (file) accepted(file);
        fileUpload().clearFiles();
    },
    onFileReject: () => {
        rejectError = m.fileDropzone_invalidType();
    },
}));
</script>

<!-- The upload veil is a sibling of the whole FileUpload, not a descendant:
     Skeleton fades the entire component to half opacity while it is disabled,
     which would dim the very indicator explaining why it is disabled. -->
<!-- h-fit as well as w-fit: this is the veil's positioning context, and a flex
     parent would otherwise stretch it past the circle it is meant to cover. -->
<div class="relative w-fit h-fit">
<FileUpload.Provider value={fileUpload} class={className}>
	<div bind:this={zone} class="relative w-fit">
		<FileUpload.Dropzone
			disableClick={asks}
			onclick={asks ? () => void choose() : undefined}
			onkeydown={asks ? chooseFromKey : undefined}
			role={asks ? 'button' : undefined}
			tabindex={asks && !busy ? 0 : undefined}
			aria-label={alt}
			class="group {size} p-0 min-h-0 rounded-full overflow-hidden relative flex items-center justify-center cursor-pointer transition-colors data-[dragging]:ring-2 data-[dragging]:ring-primary-700-300 data-[disabled]:opacity-50 data-[disabled]:cursor-not-allowed {src
				? 'bg-surface-200-800 border-0'
				: 'border-2 border-dashed border-surface-300-700 text-surface-500 hover:border-primary-500 hover:text-primary-800-200 data-[dragging]:border-primary-500'}"
		>
			{#if src}
				{#if isRemote}
					<img use:offlineImage={src} {alt} class="w-full h-full object-cover transition-opacity {removing ? 'opacity-50' : ''}" />
				{:else}
					<img {src} {alt} class="w-full h-full object-cover transition-opacity {removing ? 'opacity-50' : ''}" />
				{/if}
				<span
					class="absolute inset-0 flex items-center justify-center bg-surface-950/40 text-white opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100 transition-opacity pointer-events-none"
				>
					<Pencil size={16} />
				</span>
			{:else}
				<ImagePlus size={20} />
			{/if}
		</FileUpload.Dropzone>
		<FileUpload.HiddenInput />
		{#if camera && !native}
			<!-- The front camera: an avatar is a selfie. -->
			<input bind:this={cameraInput} type="file" accept="image/*" capture="user" class="hidden" tabindex="-1" aria-hidden="true" onchange={cameraPicked} />
		{/if}
		{#if src && onRemove}
			<button
				type="button"
				class="absolute -top-1 -right-1 rounded-full bg-surface-50-950 border border-surface-300-700 p-1 text-surface-600-400 hover:text-error-600-400 shadow-sm transition-colors"
				onclick={remove}
				aria-label={removeLabel || m.common_remove()}
				aria-busy={removing || undefined}
				{disabled}
			>
				<PendingSpinner pending={removing} size={12}><X size={12} /></PendingSpinner>
			</button>
		{/if}
	</div>
</FileUpload.Provider>
<!-- A dark scrim here, where the dropzone frame gets a near-opaque one: this
     veil covers a photo, which has to stay recognisable underneath. No label
     either — a circle this size has no room for a line of text. -->
<UploadOverlay tracker={shown} label={false} class="rounded-full bg-surface-950/65 text-white" />
</div>

{#if camera && !native}
	<PickerSheet
		bind:open={sheetOpen}
		title={alt}
		groups={[{ items: sources }]}
		value=""
		itemId={(source) => source.id}
		itemLabel={(source) => source.label}
		onpick={picked}
		noSearch
		anchor={() => zone?.querySelector<HTMLElement>('[data-part="dropzone"]') ?? null}
	>
		{#snippet item(source)}
			<span class="flex items-center gap-3">
				<source.icon size={20} class="shrink-0 text-surface-600-400" />{source.label}
			</span>
		{/snippet}
	</PickerSheet>
	<AvatarCamera bind:open={cameraOpen} onPhoto={(file) => checked(file, true)} onChoosePicture={choosePicture} />
{/if}

<ImageCrop file={cropping} {kind} maxEdge={imageMaxEdge ?? MAX_EDGE[kind]} onDone={cropped} onCancel={() => (cropping = null)} onRetake={croppingWebcam ? retakePhoto : undefined} />

{#if rejectError}
	<p class="text-error-600-400 text-sm mt-2" role="alert">{rejectError}</p>
{/if}
