<script lang="ts">
import { Trash2, X } from '@lucide/svelte';
import { createMutation } from '@tanstack/svelte-query';
import { untrack } from 'svelte';
import { flip } from 'svelte/animate';
import { dragHandleZone } from 'svelte-dnd-action';
import { verticalDragAxis } from '#lib/actions/verticalDragAxis.ts';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import DragHandle from '#lib/components/DragHandle.svelte';
import FileDropzone from '#lib/components/FileDropzone.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import RichTextArea from '#lib/components/RichTextArea.svelte';
import SkeletonList from '#lib/components/SkeletonList.svelte';
import UploadProgress from '#lib/components/UploadProgress.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { MAX_EDGE } from '#lib/image-downscale.ts';
import {
    deleteAnnouncementOptions,
    updateAnnouncementOptions,
} from '#lib/mutations/announcements.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { ApiError, apiQuery } from '#lib/query.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { toaster } from '#lib/toast.ts';
import { totalSize } from '#lib/upload.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

interface Item {
    id: string;
    kind: 'existing' | 'new';
    name: string;
    file?: File;
}

let title = $state('');
let content = $state('');
let items: Item[] = $state([]);
let originalIds: string[] = [];
let error = $state('');

const upload = new UploadTracker();

// Only the newly picked files travel on the wire; the kept ones are references.
const selectedSize = $derived(
    totalSize(
        items.flatMap((item) =>
            item.kind === 'new' && item.file ? [item.file] : [],
        ),
    ),
);

let removeDialogOpen = $state(false);
let pendingRemoveId: string | null = $state(null);

let deleteDialogOpen = $state(false);

const headerActions: HeaderAction[] = [
    {
        icon: Trash2,
        label: m.announcements_delete(),
        onclick: () => {
            deleteDialogOpen = true;
        },
    },
];

// The delete starts from the header: a failure shows in its dialog rather
// than under the form.
const deleteAnnouncement = createMutation(() =>
    deleteAnnouncementOptions(
        page.params.slug as string,
        page.params.announcementId as string,
        () => goto(`/fanfare/${page.params.slug}/announcements`),
    ),
);

/** Delete the announcement and go back to the list. Resolves to why it
 *  failed, for the dialog. */
async function handleDelete(): Promise<string | undefined> {
    if (writesBlocked()) return;
    // Not while a save is under way: it would land on a deleted announcement.
    if (deleteAnnouncement.isPending || updateAnnouncement.isPending) return;
    try {
        await deleteAnnouncement.mutateAsync();
    } catch (err) {
        return writeErrorMessage(err, m.announcements_failedToDelete);
    }
}

const maxFileSize = $derived(
    page.data.fanfare.max_attachment_size ?? 10_485_760,
);

/** Whether the announcement is on its way, and why it did not come when it
 *  failed. */
let loading = $state(true);
let failure = $state<{ status?: number } | null>(null);

/** Load the announcement from the server, never from a cache: saving a form
 *  filled from an old copy would undo the changes made since. */
async function loadAnnouncement(slug: string, announcementId: string) {
    loading = true;
    failure = null;
    // biome-ignore lint/suspicious/noExplicitAny: raw announcement payload
    let announcement: any;
    try {
        announcement = await apiQuery(
            `/api/fanfare/${slug}/announcements/${announcementId}`,
        );
    } catch (e) {
        // Another announcement opened meanwhile.
        if (announcementId !== page.params.announcementId) return;
        const status = e instanceof ApiError ? e.status : undefined;
        if (status === 403 || status === 404) {
            goto(`/fanfare/${slug}/announcements`, { replace: true });
            return;
        }
        failure = { status };
        loading = false;
        return;
    }
    if (announcementId !== page.params.announcementId) return;
    seed(announcement);
    loading = false;
}

/** Fill the form from the announcement. */
// biome-ignore lint/suspicious/noExplicitAny: raw announcement payload
function seed(announcement: any) {
    title = announcement.title ?? '';
    content = announcement.content;
    const attachments = announcement.attachments ?? [];
    originalIds = attachments.map((a: { id: string }) => a.id);
    items = attachments.map(
        (a: { id: string; original_name: string }): Item => ({
            id: a.id,
            kind: 'existing',
            name: a.original_name,
        }),
    );
}

// Again when SvelteKit keeps this page to open another announcement.
$effect(() => {
    const { slug, announcementId } = page.params;
    untrack(() => loadAnnouncement(slug as string, announcementId as string));
});

function addFiles(newFiles: File[]) {
    for (const file of newFiles) {
        items = [
            ...items,
            { id: crypto.randomUUID(), kind: 'new', name: file.name, file },
        ];
    }
}

// New files are dropped instantly; removing a saved attachment asks first.
function requestRemove(item: Item) {
    if (item.kind === 'new') {
        items = items.filter((i) => i.id !== item.id);
        return;
    }
    pendingRemoveId = item.id;
    removeDialogOpen = true;
}

function confirmRemove() {
    items = items.filter((i) => i.id !== pendingRemoveId);
    pendingRemoveId = null;
}

function handleDnd(e: CustomEvent<{ items: Item[] }>) {
    items = e.detail.items;
}

const updateAnnouncement = createMutation(() => ({
    ...updateAnnouncementOptions(
        page.params.slug as string,
        page.params.announcementId as string,
        upload,
        () =>
            goto(
                `/fanfare/${page.params.slug}/announcements/${page.params.announcementId}`,
            ),
    ),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.announcements_failedToUpdate);
    },
}));

/** Save the announcement from the form. */
function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (writesBlocked()) return;
    if (updateAnnouncement.isPending || deleteAnnouncement.isPending) return;
    error = '';
    const formData = new FormData();
    formData.append('content', content);
    if (title) formData.append('title', title);

    const keptIds = new Set(
        items.filter((i) => i.kind === 'existing').map((i) => i.id),
    );
    for (const id of originalIds) {
        if (!keptIds.has(id)) formData.append('remove_attachment_ids', id);
    }

    // Order tokens follow the on-screen order; new files are referenced by
    // their index in the appended `files` list.
    let newIndex = 0;
    for (const item of items) {
        if (item.kind === 'new' && item.file) {
            formData.append('files', item.file);
            formData.append('attachment_order', `new:${newIndex}`);
            newIndex += 1;
        } else {
            formData.append('attachment_order', item.id);
        }
    }
    updateAnnouncement.mutate(formData);
}
</script>

<svelte:head>
	<title>{m.announcements_editAnnouncement()} - {page.data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.announcements_editAnnouncement()} actions={headerActions} backHref={`/fanfare/${page.params.slug}/announcements/${page.params.announcementId}`} />

{#if failure}
	<LoadFailure retry={() => loadAnnouncement(page.params.slug as string, page.params.announcementId as string)} status={failure.status} />
{:else if loading}
	<SkeletonList count={1} lines={4} />
{:else}
	<section class="space-y-4">
		<form onsubmit={handleSubmit} class="space-y-4">
			<label class="label">
				<span class="field-label">{m.announcements_titlePlaceholder()}</span>
				<input
					type="text"
					class="input"
					bind:value={title}
					maxlength="200"
				/>
			</label>

			<div class="label">
				<label for="announcement-content" class="field-label">{m.announcements_contentPlaceholder()}</label>
				<RichTextArea
					id="announcement-content"
					class="input"
					bind:value={content}
					required
					rows={10}
				/>
			</div>

			<div class="space-y-2">
				<span class="field-label">{m.announcements_attachments()}</span>

				{#if items.length > 0}
					<ul
						class="space-y-1"
						use:dragHandleZone={{ items, flipDurationMs: 150, dropTargetStyle: {}, zoneTabIndex: -1 }} use:verticalDragAxis
						onconsider={handleDnd}
						onfinalize={handleDnd}
					>
						{#each items as item (item.id)}
							<li
								animate:flip={{ duration: 150 }}
								class="flex items-center gap-2 text-sm card preset-outlined-surface-200-800 px-2 py-2"
							>
								<DragHandle name={item.name} size={16} />
								<span class="truncate flex-1">{item.name}</span>
								<button
									type="button"
									class="p-1 hover:text-error-600-400 transition-colors"
									onclick={() => requestRemove(item)}
									aria-label={m.common_delete()}
								>
									<X size={14} />
								</button>
							</li>
						{/each}
					</ul>
				{/if}

				{#if items.length < 10}
					<FileDropzone
						accept="image/*,audio/*,application/pdf"
						maxFiles={10 - items.length}
						{maxFileSize}
						imageMaxEdge={MAX_EDGE.attachment}
						currentSize={selectedSize}
						onFiles={addFiles}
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
					disabled={updateAnnouncement.isPending || deleteAnnouncement.isPending}
				>
					{updateAnnouncement.isPending ? m.announcements_saving() : m.common_save()}
				</button>
			</div>
		</form>
	</section>
{/if}

<ConfirmDialog
	bind:open={removeDialogOpen}
	description={m.announcements_removeAttachmentConfirm()}
	confirmLabel={m.common_delete()}
	onConfirm={confirmRemove}
/>

<ConfirmDialog
	bind:open={deleteDialogOpen}
	description={m.announcements_deleteConfirm()}
	confirmLabel={m.announcements_delete()}
	onConfirm={handleDelete}
/>
