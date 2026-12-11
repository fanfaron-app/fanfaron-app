<script lang="ts">
import { Megaphone, Paperclip } from '@lucide/svelte';
import { tick } from 'svelte';
import Avatar from '#lib/components/Avatar.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import InfiniteList from '#lib/components/InfiniteList.svelte';
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import { displayLocale } from '#lib/format.ts';
import { announcementListSource } from '#lib/list-sources.ts';
import { plainText } from '#lib/markdown.ts';
import * as m from '#lib/paraglide/messages.js';
import { morphToDetail } from '#lib/view-transition.ts';

interface AnnouncementItem {
    id: string;
    title: string | null;
    content: string;
    author_name: string;
    author_avatar: string | null;
    author_email: string | null;
    author_phone: string | null;
    attachments?: { id: string }[];
    created_at: string;
    fanfare_name?: string;
    fanfare_slug?: string;
    fanfare_logo?: string | null;
}

interface Props {
    fanfareSlug: string;
    currentAnnouncementId?: string;
    /** Aggregated "all bands" mode: fetch /api/auth/announcements and show a
     *  fanfare pastille, linking each item to its own band. */
    aggregated?: boolean;
}

const {
    fanfareSlug,
    currentAnnouncementId,
    aggregated = false,
}: Props = $props();

const dateFmt = new Intl.DateTimeFormat(displayLocale(), {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
});

const scope = $derived(aggregated ? 'all' : fanfareSlug);
const source = $derived(announcementListSource<AnnouncementItem>(scope));

async function scrollToCurrent() {
    if (!currentAnnouncementId) return;
    await tick();
    document
        .getElementById(`announcement-list-${currentAnnouncementId}`)
        ?.scrollIntoView({ block: 'center' });
}

function truncate(text: string, maxLen: number): string {
    const firstLine = text.split('\n')[0];
    const clean = firstLine.replace(/[*_#[\]`>-]/g, '').trim();
    if (clean.length <= maxLen) return clean;
    return `${clean.slice(0, maxLen).trimEnd()}…`;
}
</script>

<InfiniteList queryKey={source.queryKey} queryFn={source.queryFn} onLoaded={scrollToCurrent}>
	{#snippet list(announcements)}
		<ul class="space-y-0.5" role="list">
			{#each announcements as a (a.id)}
				<li id="announcement-list-{a.id}">
					<a
						href={aggregated
							? `/fanfare/all/announcements/${a.id}?f=${a.fanfare_slug}`
							: `/fanfare/${fanfareSlug}/announcements/${a.id}`}
						aria-current={currentAnnouncementId === a.id ? 'page' : undefined}
						use:morphToDetail
						class="block rounded-lg px-3 py-2.5 border-2 relative row-press transition-colors {currentAnnouncementId === a.id ? 'bg-primary-500/10 border-primary-500/30' : 'border-transparent hover:bg-surface-100-900'}"
					>
						{#if a.title}
							<span class="font-medium text-sm line-clamp-1">{a.title}</span>
						{/if}
						<span class="text-sm text-surface-{a.title ? '400' : '600 dark:text-surface-300'} line-clamp-2">{truncate(plainText(a.content), 120)}</span>
						<div class="flex items-center gap-1.5 mt-1">
							<Avatar avatar={a.author_avatar} name={a.author_name} size="xs" />
							<span class="text-xs text-surface-400 truncate min-w-0">{a.author_name}</span>
							<span class="text-xs text-surface-400">&middot;</span>
							<time class="text-xs text-surface-400 shrink-0" datetime={a.created_at}>
								{dateFmt.format(new Date(a.created_at))}
							</time>
							{#if a.attachments?.length}
								<span class="flex items-center gap-0.5 text-xs text-surface-400 shrink-0">
									<Paperclip size={12} />{a.attachments.length}
								</span>
							{/if}
							{#if aggregated}
								<span class="text-xs text-surface-400 shrink-0">&middot;</span>
								<span class="text-xs text-surface-400 truncate min-w-0">{a.fanfare_name}</span>
							{/if}
						</div>
					</a>
				</li>
			{/each}
		</ul>
	{/snippet}
	{#snippet empty()}
		<EmptyState icon={Megaphone} message={m.announcements_noAnnouncements()} />
	{/snippet}
	<!-- Rows with the markup of the announcements, so they are as tall: two
	     lines of text, then the author. Most announcements fill both lines. -->
	{#snippet skeleton()}
		<SkeletonRows count={7} class="space-y-0.5" rowClass="block rounded-lg px-3 py-2.5 border-2 border-transparent">
			{#snippet row()}
				<span class="block text-sm"><TextBar length={34} /></span>
				<span class="block text-sm"><TextBar length={22} /></span>
				<div class="flex items-center gap-1.5 mt-1">
					<span class="w-5 h-5 shrink-0 rounded-full bg-surface-200-800"></span>
					<span class="text-xs"><TextBar length={14} /></span>
				</div>
			{/snippet}
		</SkeletonRows>
	{/snippet}
</InfiniteList>
