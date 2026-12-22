<script lang="ts">
import { createMutation } from '@tanstack/svelte-query';
import PageHeader from '#lib/components/PageHeader.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { family, followUp } from '#lib/query.ts';
import { goto } from '$app/navigation';

const { data } = $props();
const slug = $derived(data.fanfare.slug);

let name = $state('');
let errorMsg = $state('');

const createSetlist = createMutation(() => ({
    mutationFn: (setlistName: string) =>
        writeJson<{ id: string }>('POST', `/api/fanfare/${slug}/setlists`, {
            name: setlistName,
        }),
    meta: { invalidates: [family('setlists')] },
    onSuccess: (created) =>
        followUp(goto(`/fanfare/${slug}/partitions/setlists/${created.id}`)),
    onError: (err: Error) => {
        errorMsg = writeErrorMessage(err, m.setlists_failedToCreate);
    },
}));

/** Create the setlist, then open it. */
function create(event: Event) {
    event.preventDefault();
    if (writesBlocked()) return;
    if (!name.trim() || createSetlist.isPending) return;
    errorMsg = '';
    createSetlist.mutate(name.trim());
}
</script>

<svelte:head>
	<title>{m.setlists_newSetlist()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.setlists_newSetlist()} backHref="/fanfare/{slug}/partitions/setlists" />

<form onsubmit={create} class="space-y-4">
	<div class="space-y-1">
		<label for="setlist-name" class="text-sm font-semibold">{m.setlists_namePlaceholder()}</label>
		<input
			id="setlist-name"
			class="input"
			type="text"
			bind:value={name}
			maxlength="200"
			placeholder={m.setlists_namePlaceholder()}
		/>
	</div>
	{#if errorMsg}
		<p class="text-error-600-400 text-sm">{errorMsg}</p>
	{/if}
	<button use:writeGuard type="submit" class="btn preset-filled-primary-500 w-full" disabled={!name.trim() || createSetlist.isPending}>
		{createSetlist.isPending ? m.setlists_creating() : m.setlists_create()}
	</button>
</form>
