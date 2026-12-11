<script lang="ts">
import { createQuery } from '@tanstack/svelte-query';
import GettingStartedCard from '#lib/components/GettingStartedCard.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import * as m from '#lib/paraglide/messages.js';
import { gettingStartedOptions } from '#lib/queries/getting-started.ts';
import { goto } from '$app/navigation';

const { data } = $props();

const slug = $derived(data.fanfare.slug as string);
const isBoard = $derived(!!data.musician?.is_board);
const query = createQuery(() => ({
    ...gettingStartedOptions(slug),
    enabled: isBoard,
}));

// A band with no card left, or a member who is not on its board, has nothing
// to see here: home is the band's activity.
$effect(() => {
    if (!isBoard || query.data === null)
        goto(`/fanfare/${slug}/activity`, { replaceState: true });
});
</script>

<svelte:head>
	<title>{m.gettingStarted_title()} - {data.fanfare.name}</title>
</svelte:head>

<!-- Reached from the navigation, whether or not the card was closed in the
     feed. -->
<PageHeader title={m.gettingStarted_title()} backHref={`/fanfare/${slug}/activity`} />
{#if query.data}
	<GettingStartedCard {slug} card={query.data} place="page" />
{:else if query.isError}
	<p class="text-sm text-surface-600-400" role="alert">{m.common_connectionError()}</p>
{/if}
