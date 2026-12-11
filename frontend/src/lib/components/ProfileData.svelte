<script lang="ts">
import { onMount } from 'svelte';
import { accountIdentifier } from '#lib/account.ts';
import { apiFetch } from '#lib/api.ts';
import PageHeader from '#lib/components/PageHeader.svelte';
import { apiErrorMessage, readApiError } from '#lib/errors.ts';
import { downloadApiFile } from '#lib/file-actions.ts';
import { escapeHtml } from '#lib/html.ts';
import { blockedOffline, offlineGuard } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { auth, currentUser } from '#lib/stores/auth.ts';
import { goto } from '$app/navigation';

// --- Data export ---

let exporting = $state(false);
let exportError = $state('');

/** Download everything the app keeps about the account, as one JSON file. */
async function exportData() {
    if (blockedOffline()) return;
    exportError = '';
    exporting = true;
    try {
        const stamp = new Date().toISOString().slice(0, 10);
        await downloadApiFile('/api/auth/profile/export', {
            fileName: `fanfaron-export-${stamp}.json`,
            mimeType: 'application/json',
        });
    } catch {
        exportError = m.profile_exportDataFailed();
    }
    exporting = false;
}

// --- Account closure ---

let blockingBands = $state<string[] | null>(null);
let confirmInput = $state('');
let closing = $state(false);
let closeError = $state('');

// Confirmation phrase: the account's own login identifier, unambiguous and
// language-independent (phone shown in its national convention).
const confirmValue = $derived(
    $currentUser ? accountIdentifier($currentUser) : '',
);

// Without the bands that block it, the closure cannot be offered: say so
// rather than leave the card empty.
let blockersError = $state('');

onMount(async () => {
    try {
        const response = await apiFetch('/api/auth/profile/deletion-blockers');
        if (response.ok) {
            blockingBands = (await response.json()).bands ?? [];
            return;
        }
        blockersError = await readApiError(response, m.common_connectionError);
    } catch {
        blockersError = m.common_connectionError();
    }
});

/** Close the account for good, then leave for the landing page. */
async function closeAccount() {
    if (blockedOffline()) return;
    closeError = '';
    closing = true;

    const response = await apiFetch('/api/auth/profile', { method: 'DELETE' });
    if (response.ok) {
        auth.clear();
        goto('/');
        return;
    }

    const data = await response.json().catch(() => ({}));
    closeError = apiErrorMessage(data, m.profile_closeAccountFailed);
    closing = false;
}
</script>

<PageHeader title={m.profile_yourData()} backHref="/settings" />

<section class="space-y-6">
	<!-- Data portability. Kept apart from the closure below: downloading a copy
	     of your own data is not a destructive act and must not read as one. -->
	<div class="card preset-outlined-surface-500 p-4 space-y-3">
		<h2 class="text-sm font-semibold">{m.profile_downloadData()}</h2>
		<p class="text-sm text-surface-500">{m.profile_exportDataHint()}</p>
		<button
			use:offlineGuard
			type="button"
			class="btn preset-tonal w-full"
			disabled={exporting}
			onclick={exportData}
		>
			{exporting ? m.profile_exportDataPending() : m.profile_exportData()}
		</button>
		{#if exportError}
			<p class="text-error-600-400 text-sm" role="alert">{exportError}</p>
		{/if}
	</div>

	<!-- Permanent account closure, mirroring the band identity page. -->
	<div class="card preset-outlined-error-500 p-4 space-y-3">
		<h2 class="text-sm font-semibold text-error-600-400">{m.profile_closeAccount()}</h2>
		{#if blockersError}
			<p class="text-error-600-400 text-sm" role="alert">{blockersError}</p>
		{:else if blockingBands && blockingBands.length > 0}
			<p class="text-sm text-surface-500">{@html m.profile_closeAccountBlocked({ bands: escapeHtml(blockingBands.join(', ')) })}</p>
		{:else if blockingBands !== null}
			<p class="text-sm text-surface-500">{m.profile_closeAccountHint()}</p>
			<label for="close-confirm" class="text-sm text-surface-600-400">
				{@html m.profile_closeAccountConfirm({ value: escapeHtml(confirmValue) })}
			</label>
			<div class="flex flex-col gap-2">
				<input
					id="close-confirm"
					type="text"
					class="input w-full"
					autocomplete="off"
					bind:value={confirmInput}
					disabled={closing}
				/>
				<button
					use:offlineGuard
					type="button"
					class="btn preset-filled-error-500 w-full"
					disabled={closing || confirmInput.trim() !== confirmValue}
					onclick={closeAccount}
				>
					{m.profile_closeAccount()}
				</button>
			</div>
			{#if closeError}
				<p class="text-error-600-400 text-sm" role="alert">{closeError}</p>
			{/if}
		{/if}
	</div>
</section>
