<script lang="ts">
import type { QueryKey } from '@tanstack/svelte-query';
import type { ComponentProps } from 'svelte';
import DetailGate from '#lib/components/DetailGate.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { createDetailQuery } from '#lib/detail-query.svelte.ts';
import { setlistLength, tunesLine } from '#lib/duration.ts';
import { findListItem } from '#lib/list-query.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import type { SetlistSummary, SetlistTunes } from '#lib/queries/setlists.ts';
import { family } from '#lib/query.ts';
import { page } from '$app/state';
import SetlistDetail from './SetlistDetail.svelte';
import SetlistDetailSkeleton from './SetlistDetailSkeleton.svelte';

interface Props {
    /** The band context of the layout, and the setlist the load started. */
    data: ComponentProps<typeof SetlistDetail>['data'] & {
        queryKey: QueryKey;
        path: string;
        setlistId: string;
    };
}

const { data }: Props = $props();

const listHref = $derived(
    page.params.slug === ALL_SCOPE
        ? `/fanfare/${ALL_SCOPE}/partitions/setlists`
        : `/fanfare/${data.fanfare.slug}/partitions/setlists`,
);

// Leaves for the list when the setlist is gone.
const query = createDetailQuery<SetlistTunes>(
    () => ({ queryKey: data.queryKey, path: data.path }),
    () => ({ href: listHref, enabled: true }),
);

// What the list of setlists knew, shown while the tunes load.
const seed = $derived(
    findListItem<SetlistSummary>(family('setlists'), data.setlistId),
);
</script>

<DetailGate {query}>
	{#snippet content(setlist)}
		<SetlistDetail {data} {setlist} />
	{/snippet}
	{#snippet skeleton()}
		<PageHeader
			title={seed?.name ?? ''}
			subtitle={seed ? tunesLine(seed.tune_count, setlistLength(seed)) : null}
			backHref={listHref}
		/>
		<SetlistDetailSkeleton count={seed?.tune_count} />
	{/snippet}
</DetailGate>
