<script lang="ts">
import { LoaderCircle } from '@lucide/svelte';
import { createMutation } from '@tanstack/svelte-query';
import { apiUrl } from '#lib/api.ts';
import { SLOW_AFTER_MS } from '#lib/autosave.svelte.ts';
import AvatarDropzone from '#lib/components/AvatarDropzone.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { debounce } from '#lib/debounce.ts';
import { writeErrorMessage } from '#lib/errors.ts';
import { escapeHtml } from '#lib/html.ts';
import { MAX_EDGE } from '#lib/image-downscale.ts';
import {
    type BandSettingsResponse,
    updateBandOptions,
} from '#lib/mutations/band.ts';
import {
    thenNext,
    uploadForm,
    writeDelete,
    writeJson,
} from '#lib/mutations/write.ts';
import { blockedOffline, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { qk } from '#lib/query.ts';
import { auth } from '#lib/stores/auth.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { goto, refreshAll } from '$app/navigation';
import { page } from '$app/state';

const { data } = $props();

const slug = $derived(page.params.slug as string);

// Board-only page: a plain member is sent back to the settings hub.
$effect(() => {
    if (!data.musician.is_board) goto(`/fanfare/${slug}/settings`);
});

// svelte-ignore state_referenced_locally
let name = $state(data.fanfare.name);
// svelte-ignore state_referenced_locally
let tagline = $state(data.fanfare.tagline ?? '');
// svelte-ignore state_referenced_locally
let logoUrl: string | null = $state(data.fanfare.logo);

// This page persists across a scope switch that keeps the sub-route, so the
// $state above (seeded once) would otherwise show the previous band. Re-seed
// the editable fields whenever the band changes.
// svelte-ignore state_referenced_locally
let seededSlug = slug;
$effect(() => {
    if (seededSlug === slug) return;
    seededSlug = slug;
    name = data.fanfare.name;
    tagline = data.fanfare.tagline ?? '';
    logoUrl = data.fanfare.logo;
});

let error = $state('');
let showDeleteConfirm = $state(false);
let deleteConfirmName = $state('');

const logoUpload = new UploadTracker();

// The page stays open across a scope switch: an answer for a band no longer
// shown changes nothing on screen.
const settingsMutation = createMutation(() => updateBandOptions(slug));

/** Save the band name and tagline (skips when unchanged). */
function saveSettings() {
    if (writesBlocked()) return;
    const trimmedName = name.trim();
    if (!trimmedName) return;
    if (
        trimmedName === data.fanfare.name &&
        (tagline.trim() || null) === data.fanfare.tagline
    )
        return;

    error = '';
    const band = slug;
    settingsMutation.mutate(
        { name: trimmedName, tagline: tagline.trim() || null },
        {
            onSuccess: (result: BandSettingsResponse) => {
                if (band !== slug) return;
                data.fanfare.name = result.name;
                data.fanfare.tagline = result.tagline;
                auth.check(true);
            },
            onError: (err: Error) => {
                if (band === slug) {
                    error = writeErrorMessage(err, m.settings_failedToSave);
                }
            },
        },
    );
}

const debouncedSaveSettings = debounce(() => saveSettings(), 2000);

// A save says so only once it is slow, as on the edit pages: a quick one
// would only flash.
let slowSave = $state(false);
$effect(() => {
    if (!settingsMutation.isPending) {
        slowSave = false;
        return;
    }
    const timer = setTimeout(() => {
        slowSave = true;
    }, SLOW_AFTER_MS);
    return () => clearTimeout(timer);
});

/** A logo change, and the band it is for: the page may switch band
 *  meanwhile. */
interface LogoChange {
    bandSlug: string;
    form?: FormData;
}

// The band context and the account's bands carry the logo. Every band's
// context is invalidated: the options follow the band shown, which may have
// changed since the call. An answer for a band no longer shown changes
// nothing on screen.
const logoMutation = createMutation(() => ({
    mutationFn: ({ bandSlug, form }: LogoChange) =>
        uploadForm<{ logo: string | null }>(
            `/api/fanfare/${bandSlug}/logo`,
            form ?? new FormData(),
            logoUpload,
        ),
    meta: { invalidates: [['fanfare']] },
    onSuccess: (result, { bandSlug }) => {
        auth.check(true);
        if (bandSlug !== slug) return;
        logoUrl = result.logo;
        data.fanfare.logo = result.logo;
    },
    onError: (err: Error, { bandSlug }) => {
        if (bandSlug !== slug) return;
        error = writeErrorMessage(err, m.settings_failedToUploadLogo);
    },
}));

const removeLogoMutation = createMutation(() => ({
    mutationFn: ({ bandSlug }: LogoChange) =>
        writeDelete(`/api/fanfare/${bandSlug}/logo`),
    meta: { invalidates: [['fanfare']] },
    onSuccess: (_answer, { bandSlug }) => {
        auth.check(true);
        if (bandSlug !== slug) return;
        logoUrl = null;
        data.fanfare.logo = null;
    },
    onError: (err: Error, { bandSlug }) => {
        if (bandSlug !== slug) return;
        error = writeErrorMessage(err, m.settings_failedToDeleteLogo);
    },
}));

// One logo change at a time: whichever answered last would decide what the
// page shows, whatever order the server applied them in.
const logoBusy = $derived(
    logoMutation.isPending || removeLogoMutation.isPending,
);

// The band context carries the deletion date, which blocks the band's pages.
const deletionMutation = createMutation(() => ({
    ...thenNext([qk.fanfare(slug)], () => refreshAll()),
    mutationFn: () =>
        writeJson('POST', `/api/fanfare/${slug}/request-deletion`),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.settings_failedToRequestDeletion);
    },
    onSettled: () => {
        showDeleteConfirm = false;
        deleteConfirmName = '';
    },
}));

/** Upload or replace the band logo. */
function uploadLogo(file: File) {
    if (writesBlocked() || logoBusy) return;
    error = '';
    const formData = new FormData();
    formData.append('file', file);
    logoMutation.mutate({ bandSlug: slug, form: formData });
}

/** Remove the band logo. */
/** Take the logo away. The dropzone waits for it: the error shows below. */
async function deleteLogo(): Promise<void> {
    if (writesBlocked() || logoBusy) return;
    error = '';
    await removeLogoMutation.mutateAsync({ bandSlug: slug }).catch(() => {});
}

/** Schedule the band for deletion (30-day grace period). */
function requestDeletion() {
    if (blockedOffline()) return;
    error = '';
    deletionMutation.mutate();
}
</script>

<svelte:head>
	<title>{m.settings_identity()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.settings_identity()} backHref={`/fanfare/${slug}/settings`} />

<section class="space-y-6">
	{#if error}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
	{/if}

	<div class="space-y-4">
		<div class="flex flex-col items-center gap-2">
			<span class="text-sm font-semibold">{m.settings_logo()}</span>
			<AvatarDropzone
				src={logoUrl ? apiUrl(logoUrl) : null}
				alt={`${data.fanfare.name} logo`}
				size="w-28 h-28"
				removeLabel={m.settings_removeLogo()}
				imageMaxEdge={MAX_EDGE.logo}
				kind="logo"
				tracker={logoUpload}
				disabled={logoMutation.isPending}
				onFile={uploadLogo}
				onRemove={deleteLogo}
			/>
		</div>

		<div class="space-y-1">
			<label for="name" class="text-sm font-semibold">{m.settings_name()}</label>
			<input
				id="name"
				type="text"
				class="input"
				enterkeyhint="done"
				bind:value={name}
				maxlength={200}
				oninput={() => debouncedSaveSettings()}
				onblur={() => saveSettings()}
			/>
		</div>

		<div class="space-y-1">
			<label for="tagline" class="text-sm font-semibold">{m.settings_tagline()}</label>
			<input
				id="tagline"
				type="text"
				class="input"
				enterkeyhint="done"
				bind:value={tagline}
				placeholder={m.settings_taglinePlaceholder()}
				oninput={() => debouncedSaveSettings()}
				onblur={() => saveSettings()}
			/>
		</div>
		<!-- Always there, so a screen reader hears the text once it appears. -->
		<p class="flex items-center gap-1.5 text-xs text-surface-600-400 empty:hidden" role="status">{#if slowSave}<LoaderCircle size={12} class="animate-spin" />{m.autosave_saving()}{/if}</p>
	</div>

	<!-- Danger zone: deleting the band lives on its identity page (GitHub-style). -->
	<div class="card preset-outlined-error-500 p-4 space-y-3">
		<h3 class="text-sm font-semibold text-error-600-400">{m.settings_dangerZone()}</h3>
		<p class="text-sm text-surface-500">{m.settings_dangerHint()}</p>
		{#if showDeleteConfirm}
			<p class="text-sm">
				{@html m.settings_deleteConfirmMessage({ name: escapeHtml(data.fanfare.name) })}
			</p>
			<div class="flex gap-2">
				<input
					type="text"
					bind:value={deleteConfirmName}
					placeholder={m.dashboard_bandNamePlaceholder()}
					enterkeyhint="send"
					class="input flex-1"
					disabled={deletionMutation.isPending}
				/>
				<button
					type="button"
					class="btn btn-sm preset-filled-error-500"
					disabled={deletionMutation.isPending || deleteConfirmName !== data.fanfare.name}
					onclick={requestDeletion}
				>
					{deletionMutation.isPending ? m.settings_deleting() : m.settings_confirmDeletion()}
				</button>
				<button
					type="button"
					class="btn btn-sm preset-tonal"
					onclick={() => {
						showDeleteConfirm = false;
						deleteConfirmName = '';
					}}
					disabled={deletionMutation.isPending}
				>
					{m.common_cancel()}
				</button>
			</div>
		{:else}
			<button
				type="button"
				class="btn preset-filled-error-500 w-full"
				onclick={() => {
					showDeleteConfirm = true;
				}}
			>
				{m.settings_deleteThisBand()}
			</button>
		{/if}
	</div>
</section>
