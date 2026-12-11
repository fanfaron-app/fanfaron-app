<script lang="ts">
import { Paperclip, X } from '@lucide/svelte';
import { createMutation } from '@tanstack/svelte-query';
import FileDropzone from '#lib/components/FileDropzone.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import RichTextArea from '#lib/components/RichTextArea.svelte';
import UploadProgress from '#lib/components/UploadProgress.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { formatBytes } from '#lib/format.ts';
import { MAX_EDGE } from '#lib/image-downscale.ts';
import { createAnnouncementOptions } from '#lib/mutations/announcements.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { totalSize } from '#lib/upload.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

let newTitle = $state('');
let newContent = $state('');
let files: File[] = $state([]);
let error = $state('');

const maxFileSize = $derived(
    page.data.fanfare.max_attachment_size ?? 10_485_760,
);

const upload = new UploadTracker();

function removeFile(index: number) {
    files = files.filter((_, i) => i !== index);
}

const createAnnouncement = createMutation(() => ({
    ...createAnnouncementOptions(page.params.slug as string, upload, () =>
        goto(`/fanfare/${page.params.slug}/announcements`),
    ),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.announcements_failedToCreate);
    },
}));

/** Post the announcement from the form. */
function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (writesBlocked()) return;
    if (createAnnouncement.isPending) return;
    error = '';
    const formData = new FormData();
    formData.append('content', newContent);
    if (newTitle) formData.append('title', newTitle);
    for (const file of files) {
        formData.append('files', file);
    }
    createAnnouncement.mutate(formData);
}
</script>

<svelte:head>
	<title>{m.announcements_newAnnouncement()} - {page.data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.announcements_postAnnouncement()} backHref={`/fanfare/${page.params.slug}/announcements`} />

<section class="space-y-4">
	<form onsubmit={handleSubmit} class="space-y-4">
		<label class="label">
			<span class="field-label">{m.announcements_titlePlaceholder()}</span>
			<input
				type="text"
				class="input"
				bind:value={newTitle}
				maxlength="200"
			/>
		</label>

		<div class="label">
			<label for="announcement-content" class="field-label">{m.announcements_contentPlaceholder()}</label>
			<RichTextArea
				id="announcement-content"
				class="input"
				bind:value={newContent}
				required
				rows={10}
			/>
		</div>

		<div class="space-y-2">
			<span class="field-label">{m.announcements_attachments()}</span>

			{#if files.length > 0}
				<div class="space-y-1">
					{#each files as file, i}
						<div class="flex items-center gap-2 text-sm card preset-outlined-surface-200-800 px-3 py-2">
							<Paperclip size={14} class="text-surface-400 shrink-0" />
							<span class="truncate flex-1">{file.name}</span>
							<span class="text-xs text-surface-400 shrink-0">{formatBytes(file.size)}</span>
							<button
								type="button"
								class="p-1 hover:text-error-600-400 transition-colors"
								onclick={() => removeFile(i)}
								aria-label={m.common_delete()}
							>
								<X size={14} />
							</button>
						</div>
					{/each}
				</div>
			{/if}

			{#if files.length < 10}
				<FileDropzone
					accept="image/*,audio/*,application/pdf"
					maxFiles={10 - files.length}
					{maxFileSize}
					imageMaxEdge={MAX_EDGE.attachment}
					currentSize={totalSize(files)}
					onFiles={(fs) => (files = [...files, ...fs])}
				/>
			{/if}
		</div>

		{#if error}
			<p class="text-error-600-400 text-sm" role="alert">{error}</p>
		{/if}

		<UploadProgress tracker={upload} />

		<div class="flex gap-3 border-t border-surface-200-800 pt-5">
			<button
				use:writeGuard
				type="submit"
				class="btn preset-filled-primary-500 flex-1"
				disabled={createAnnouncement.isPending}
			>
				{createAnnouncement.isPending ? m.announcements_posting() : m.announcements_postAnnouncement()}
			</button>
		</div>
	</form>
</section>
