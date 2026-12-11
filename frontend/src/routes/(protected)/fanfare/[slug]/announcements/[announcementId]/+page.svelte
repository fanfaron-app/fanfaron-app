<script lang="ts">
import { Pencil, Share2 } from '@lucide/svelte';
import type { QueryKey } from '@tanstack/svelte-query';
import { apiUrl } from '#lib/api.ts';
import type { Attachment } from '#lib/attachments.ts';
import AttachmentGrid from '#lib/components/AttachmentGrid.svelte';
import Fab from '#lib/components/Fab.svelte';
import Markdown from '#lib/components/Markdown.svelte';
import MemberAvatar from '#lib/components/MemberAvatar.svelte';
import MemberName from '#lib/components/MemberName.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { createDetailQuery } from '#lib/detail-query.svelte.ts';
import { displayLocale } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';
import { apiQuery, qk } from '#lib/query.ts';
import { shareThing } from '#lib/share.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { page } from '$app/state';

/** What this component reads, rather than one route's whole data.
 *
 * It is rendered from two places — its own route, and the activity feed's
 * polymorphic detail route — whose load functions return different shapes that
 * happen to share what is needed here. Naming a route's `PageData` would fit one
 * caller and reject the other, which is what the `any` was hiding. */
interface Props {
    data: {
        fanfare: { slug: string; name: string };
        musician: { is_board: boolean };
        /** Straight off the wire: the load does not check its shape. */
        announcement: unknown;
        /** The announcement's cache entry and API path, which the page
         *  watches. */
        queryKey: QueryKey;
        path: string;
    };
    preview?: boolean;
    /** A swipe has committed to this preview: declare the header now, so the
     *  chrome names the panel sliding in rather than the one leaving. */
    committed?: boolean;
    backHref?: string;
}

let { data, preview = false, committed = false, backHref }: Props = $props();

// The load hands the body back as `unknown` — it comes off the wire and nothing
// checks its shape — so the claim about it is made here, once and by name,
// rather than left as an `any` that spreads through everything below.
const loaded = $derived(data.announcement as AnnouncementDetail);

interface AnnouncementDetail {
    id: string;
    title: string | null;
    content: string;
    /** The code of its short link. Absent from a copy cached before the API
     *  sent it. */
    share_code?: string;
    author_musician_id: string;
    author_has_left: boolean;
    author_name: string;
    author_avatar: string | null;
    author_email: string | null;
    author_phone: string | null;
    attachments: Attachment[];
    created_at: string;
}

// Watch the entry the load filled: the refreshed copy replaces a cached one on
// screen, and a deleted announcement sends the reader back to the list.
const query = createDetailQuery(
    () => ({ queryKey: data.queryKey, path: data.path, initial: loaded }),
    () => ({
        href: backHref ?? `/fanfare/${page.params.slug}/announcements`,
        enabled: !preview,
    }),
);
const announcement = $derived(query.data);

const attachments = $derived(announcement.attachments ?? []);
/** A recording plays in the page, rather than as a tile. */
function isRecording(att: Attachment): boolean {
    return att.content_type?.startsWith('audio/') ?? false;
}
const recordings = $derived(attachments.filter(isRecording));
const tiles = $derived(attachments.filter((att) => !isRecording(att)));

const fanfareSlug = $derived(data.fanfare.slug);
const author = $derived({
    musicianId: announcement.author_musician_id,
    name: announcement.author_name,
    avatar: announcement.author_avatar,
    email: announcement.author_email,
    phone: announcement.author_phone,
    hasLeft: announcement.author_has_left,
});
// Scope slug ('all' in the aggregated view, the band slug in mono): drives the
// back/return navigation so it stays in the scope the detail was opened from.
const scopeSlug = $derived(page.params.slug);
const editHref = $derived(
    `/fanfare/${fanfareSlug}/announcements/${announcement.id}/edit`,
);

// Deleting an announcement lives in its edit page, not here: reading and
// destroying are different intents.
const detailActions: HeaderAction[] = $derived([
    {
        icon: Share2,
        label: m.announcements_share(),
        onclick: () =>
            shareThing({
                slug: fanfareSlug,
                kind: 'announcement',
                id: announcement.id,
                code: announcement.share_code,
                title: announcement.title || m.announcements_heading(),
                text: data.fanfare.name,
            }),
        // Works offline: the code is in the copy the app keeps.
        offlineSafe: true,
    },
    ...(data.musician.is_board
        ? [{ icon: Pencil, label: m.common_edit(), href: editHref }]
        : []),
]);

const dateFmt = new Intl.DateTimeFormat(displayLocale(), {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
});
</script>

<svelte:head>
	{#if !preview}
		<title>{announcement.title || m.announcements_heading()} - {data.fanfare.name} - Fanfaron</title>
	{/if}
</svelte:head>

{#if !preview || committed}
	<PageHeader title={announcement.title || m.announcements_heading()} actions={detailActions} backHref={backHref ?? `/fanfare/${scopeSlug}/announcements`} />
{/if}

<section class="space-y-6">
	<div class="flex items-center gap-3 text-sm text-surface-400">
		<MemberAvatar slug={fanfareSlug} person={author} besideName />
		<div>
			<MemberName slug={fanfareSlug} person={author} />
			<time class="block text-xs" datetime={announcement.created_at}>
				{dateFmt.format(new Date(announcement.created_at))}
			</time>
		</div>
	</div>

	<Markdown content={announcement.content} />

	<!-- The files as on an event: tiles that open in the viewer. A
	     recording plays here, under them. -->
	{#if tiles.length > 0}
		<AttachmentGrid attachments={tiles} viewerTitle={announcement.title || m.announcements_heading()} />
	{/if}
	{#each recordings as att (att.id)}
		<div class="space-y-1">
			<p class="text-xs text-surface-400 truncate">{att.original_name}</p>
			<!-- svelte-ignore a11y_media_has_caption -->
			<audio controls src={apiUrl(att.filename)} class="w-full"></audio>
		</div>
	{/each}
</section>

{#if !preview && data.musician.is_board}
	<Fab href={editHref} label={m.common_edit()}>
		{#snippet icon()}
			<Pencil size={24} />
		{/snippet}
	</Fab>
{/if}
