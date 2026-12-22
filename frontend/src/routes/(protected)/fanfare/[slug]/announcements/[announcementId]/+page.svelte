<script lang="ts">
import type { QueryKey } from '@tanstack/svelte-query';
import type { ComponentProps } from 'svelte';
import DetailGate from '#lib/components/DetailGate.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { createDetailQuery } from '#lib/detail-query.svelte.ts';
import { findListItem } from '#lib/list-query.ts';
import * as m from '#lib/paraglide/messages.js';
import { family } from '#lib/query.ts';
import { page } from '$app/state';
import AnnouncementDetail from './AnnouncementDetail.svelte';
import AnnouncementDetailSkeleton from './AnnouncementDetailSkeleton.svelte';

type DetailData = ComponentProps<typeof AnnouncementDetail>['data'];

/** What a row of the list knows of an announcement. */
interface AnnouncementRow {
    id: string;
    title: string | null;
    content: string;
    author_name: string;
    author_avatar: string | null;
    attachments?: { id: string }[];
    created_at: string;
}

interface Props {
    /** The band context of the layout, and the announcement the load
     *  started. */
    data: Pick<DetailData, 'fanfare' | 'musician'> & {
        queryKey: QueryKey;
        path: string;
        announcementId: string;
    };
    /** A swipe preview, beside the page being read. */
    preview?: boolean;
    /** A swipe has committed to this preview: declare the header now, so the
     *  chrome names the panel sliding in rather than the one leaving. */
    committed?: boolean;
    backHref?: string;
}

let { data, preview = false, committed = false, backHref }: Props = $props();

const back = $derived(backHref ?? `/fanfare/${page.params.slug}/announcements`);

// Leaves for the list when the announcement is gone.
const query = createDetailQuery<DetailData['announcement']>(
    () => ({ queryKey: data.queryKey, path: data.path }),
    () => ({ href: back, enabled: !preview }),
);

// What the list row knew, shown while the rest loads.
const seed = $derived(
    findListItem<AnnouncementRow>(family('announcements'), data.announcementId),
);
</script>

<DetailGate {query} {preview}>
	{#snippet content(announcement)}
		<AnnouncementDetail data={{ fanfare: data.fanfare, musician: data.musician, announcement }} {preview} {committed} {backHref} />
	{/snippet}
	{#snippet skeleton()}
		{#if !preview || committed}
			<PageHeader title={seed ? seed.title || m.announcements_heading() : ''} backHref={back} />
		{/if}
		<AnnouncementDetailSkeleton {seed} />
	{/snippet}
</DetailGate>
