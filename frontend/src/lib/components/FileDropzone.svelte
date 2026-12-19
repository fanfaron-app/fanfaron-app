<script lang="ts">
import { Camera, Upload } from '@lucide/svelte';
import { FileUpload, useFileUpload } from '@skeletonlabs/skeleton-svelte';
import UploadOverlay from '#lib/components/UploadOverlay.svelte';
import { formatBytes } from '#lib/format.ts';
import { downscaleImage } from '#lib/image-downscale.ts';
import * as m from '#lib/paraglide/messages.js';
import { coarsePointer } from '#lib/stores/device.ts';
import { MAX_REQUEST_BYTES, totalSize } from '#lib/upload.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';

interface Props {
    accept?: string | string[];
    maxFiles?: number;
    maxFileSize?: number;
    camera?: boolean;
    disabled?: boolean;
    /** Defaults to the largest size allowed, when there is one. */
    hint?: string;
    /** Longest edge kept when an image is picked, from MAX_EDGE. Leave unset
     *  where images aren't expected — PDFs pass through either way. */
    imageMaxEdge?: number;
    imageQuality?: number;
    /** Weight of what the parent has already collected, so the ceiling applies
     *  to the request as a whole and not to one dropzone's share of it. */
    currentSize?: number;
    /** Set only where dropping a file uploads it there and then, so the frame
     *  can show that upload too. Where the files travel with a form instead,
     *  the request covers several fields and belongs by the submit button. */
    tracker?: UploadTracker;
    onFiles: (files: File[]) => void;
}

let {
    accept,
    maxFiles = 1,
    maxFileSize,
    camera = false,
    disabled = false,
    hint,
    imageMaxEdge,
    imageQuality,
    currentSize = 0,
    tracker,
    onFiles,
}: Props = $props();

let rejectError = $state('');

// Shrinking a 12-megapixel photo is not instant on a phone, and nothing else
// on screen would move while it happens.
const preparing = new UploadTracker();

const uid = $props.id();

const acceptList = $derived(
    typeof accept === 'string'
        ? accept.split(',').map((s) => s.trim())
        : accept,
);

/** Turn the first rejection reason into a human message.
 *
 * Size is not among the codes handled here: it is checked below, on what comes
 * out of the shrinking step rather than on what was picked. */
function describeReject(rejections: { errors: string[] }[]): string {
    const codes = new Set(rejections.flatMap((r) => r.errors));
    if (codes.has('TOO_MANY_FILES')) {
        return m.fileDropzone_tooMany({ count: String(maxFiles) });
    }
    return m.fileDropzone_invalidType();
}

/** Shrink what can be shrunk, then check what will actually be sent. */
async function accepted(files: File[]) {
    rejectError = '';
    preparing.prepare();
    try {
        const prepared = imageMaxEdge
            ? await Promise.all(
                  files.map((file) =>
                      downscaleImage(file, imageMaxEdge, imageQuality),
                  ),
              )
            : files;

        if (maxFileSize !== undefined) {
            const oversized = prepared.find((file) => file.size > maxFileSize);
            if (oversized) {
                rejectError = m.fileDropzone_tooLarge({
                    size: formatBytes(maxFileSize),
                });
                return;
            }
        }

        if (currentSize + totalSize(prepared) > MAX_REQUEST_BYTES) {
            rejectError = m.fileDropzone_totalTooLarge({
                size: formatBytes(MAX_REQUEST_BYTES),
            });
            return;
        }

        onFiles(prepared);
    } finally {
        preparing.reset();
    }
}

const busy = $derived(
    disabled || preparing.phase !== 'idle' || tracker?.visible === true,
);

// Preparing runs first and hands over to the parent's upload, so at most one
// of the two ever has anything to show.
const shown = $derived(preparing.phase !== 'idle' ? preparing : tracker);

const fileUpload = useFileUpload(() => ({
    id: uid,
    accept: acceptList,
    maxFiles,
    disabled: busy,
    onFileAccept: (details) => {
        // Clearing calls back with no files. It must come first: Zag ignores
        // it once the dropzone is disabled, which preparing the files does.
        if (details.files.length === 0) return;
        fileUpload().clearFiles();
        void accepted(details.files);
    },
    onFileReject: (details) => {
        rejectError = describeReject(details.files);
    },
}));

// A second, capture-enabled input backs the optional "Take photo" button;
// a live camera is not a drop target, so it stays a plain trigger.
const cameraUpload = useFileUpload(() => ({
    id: `${uid}-camera`,
    accept: ['image/*'],
    maxFiles,
    capture: 'environment',
    disabled: busy,
    onFileAccept: (details) => {
        if (details.files.length === 0) return;
        cameraUpload().clearFiles();
        void accepted(details.files);
    },
    onFileReject: (details) => {
        rejectError = describeReject(details.files);
    },
}));

// Without a hint of its own, the dropzone says how large a file may be.
const shownHint = $derived(
    hint ??
        (maxFileSize
            ? m.fileDropzone_maxFileSize({ size: formatBytes(maxFileSize) })
            : undefined),
);
</script>

<!-- The overlay is a sibling of the FileUpload, not a descendant: Skeleton fades
     the entire component to half opacity while it is disabled, which would dim
     the very indicator explaining why it is disabled. -->
<div class="relative">
	<FileUpload.Provider value={fileUpload}>
		<FileUpload.Dropzone
			class="flex flex-col items-center justify-center gap-1.5 rounded-lg border-2 border-dashed border-surface-300-700 p-6 text-center text-sm text-surface-500 cursor-pointer transition-colors hover:border-primary-500 hover:text-primary-800-200 data-[dragging]:border-primary-500 data-[dragging]:bg-primary-500/10 data-[dragging]:text-primary-800-200 data-[disabled]:opacity-50 data-[disabled]:cursor-not-allowed data-[disabled]:hover:border-surface-300-700 data-[disabled]:hover:text-surface-500"
		>
			<Upload size={22} />
			<!-- Nothing is dragged on a touch screen: there the zone is only tapped. -->
			<span>
				{#if !$coarsePointer}
					{m.fileDropzone_prompt()}
				{:else if maxFiles > 1}
					{m.fileDropzone_chooseFiles()}
				{:else}
					{m.fileDropzone_chooseFile()}
				{/if}
			</span>
			{#if shownHint}
				<span class="text-xs text-surface-400">{shownHint}</span>
			{/if}
		</FileUpload.Dropzone>
		<FileUpload.HiddenInput />
	</FileUpload.Provider>
	<!-- Near-opaque rather than a dark scrim: the frame sits in a form, and a
	     translucent veil would leave the dashed border and the prompt showing
	     through the thing that replaces them. -->
	<UploadOverlay tracker={shown} class="rounded-lg bg-surface-50-950/95 text-primary-800-200" />
</div>

{#if camera && $coarsePointer}
	<FileUpload.Provider value={cameraUpload}>
		<!-- Full-size button, not btn-sm: this one only ever renders on a coarse
		     pointer, so the compact variant would hand touch users the one
		     control that misses the 48dp target. -->
		<FileUpload.Trigger class="btn preset-tonal mt-2" disabled={busy}>
			<Camera />
			{m.fileDropzone_takePhoto()}
		</FileUpload.Trigger>
		<FileUpload.HiddenInput />
	</FileUpload.Provider>
{/if}

{#if rejectError}
	<p class="text-error-600-400 text-sm mt-2" role="alert">{rejectError}</p>
{/if}
