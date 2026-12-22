<script lang="ts">
import type { QueryKey } from '@tanstack/svelte-query';
import type { ComponentProps } from 'svelte';
import DetailGate from '#lib/components/DetailGate.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { createDetailQuery } from '#lib/detail-query.svelte.ts';
import { findListItem } from '#lib/list-query.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { type PieceDetailResponse, pieceDetailData } from '#lib/pieces.ts';
import type { SetlistTunes } from '#lib/queries/setlists.ts';
import { family, qk, queryClient } from '#lib/query.ts';
import { page } from '$app/state';
import PieceDetail from './PieceDetail.svelte';
import PieceDetailSkeleton from './PieceDetailSkeleton.svelte';

type DetailData = ComponentProps<typeof PieceDetail>['data'];

/** What a row of the library knows of a piece. */
interface PieceRow {
    id: string;
    title: string;
    composer: string | null;
    is_active: boolean;
    /** Absent from the list of every piece of a band. */
    part_count?: number;
}

interface Props {
    /** The band context of the layout, and the piece the load started. */
    data: Omit<DetailData, 'piece' | 'setlist' | 'previousId' | 'nextId'> & {
        queryKey: QueryKey;
        path: string;
        pieceId: string;
    };
    /** A swipe preview, beside the page being read. */
    preview?: boolean;
    /** A swipe has committed to this preview: declare the header now, so the
     *  chrome names the panel sliding in rather than the one leaving. */
    committed?: boolean;
    backHref?: string;
    /** False where the piece has no previous or next one, as in the feed. */
    neighbors?: boolean;
}

let {
    data,
    preview = false,
    committed = false,
    backHref,
    neighbors = true,
}: Props = $props();

const scopeSlug = $derived(page.params.slug);
const isAll = $derived(scopeSlug === ALL_SCOPE);
const setlistId = $derived(page.url.searchParams.get('setlist'));
const position = $derived(Number(page.url.searchParams.get('pos')));

// Where the back button goes: the setlist the piece is read in, or the library.
const back = $derived.by(() => {
    if (backHref) return backHref;
    if (!setlistId) return `/fanfare/${scopeSlug}/partitions`;
    if (isAll) {
        return `/fanfare/${ALL_SCOPE}/partitions/setlists/${setlistId}?f=${data.fanfare.slug}`;
    }
    return `/fanfare/${data.fanfare.slug}/partitions/setlists/${setlistId}`;
});

// Leaves for where the back button goes when the piece is gone.
const query = createDetailQuery<PieceDetailResponse>(
    () => ({ queryKey: data.queryKey, path: data.path }),
    () => ({ href: back, enabled: !preview }),
);

// What a list knew of the piece, shown while the rest loads: the setlist it
// is read in, or a list of the library.
const seed = $derived.by(() => {
    if (setlistId && !preview) {
        const setlist = queryClient.getQueryData<SetlistTunes>(
            qk.setlist(data.fanfare.slug, setlistId),
        );
        const tune = setlist?.items[position];
        if (tune?.piece_id === data.pieceId) {
            return {
                title: tune.title,
                composer: tune.composer,
                isActive: true,
                parts: undefined,
                subtitle: `${setlist?.name} · ${m.setlists_position({ position: position + 1, total: setlist?.items.length ?? 0 })}`,
            };
        }
    }
    const row = findListItem<PieceRow>(family('pieces'), data.pieceId);
    if (!row) return undefined;
    return {
        title: row.title,
        composer: row.composer,
        isActive: row.is_active,
        parts: row.part_count,
        subtitle: null,
    };
});
</script>

<DetailGate {query} {preview}>
	{#snippet content(piece)}
		<PieceDetail data={pieceDetailData(data, piece, neighbors)} {preview} {committed} {backHref} />
	{/snippet}
	{#snippet skeleton()}
		{#if !preview || committed}
			<PageHeader
				title={seed?.title ?? ''}
				titleSuffix={seed?.composer}
				badge={seed && !seed.isActive ? m.partitions_archivedBadge() : null}
				subtitle={seed?.subtitle}
				backHref={back}
			/>
		{/if}
		<PieceDetailSkeleton parts={seed?.parts} />
	{/snippet}
</DetailGate>
