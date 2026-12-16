<script lang="ts">
import InvitationDetail from '#lib/components/InvitationDetail.svelte';
import { page } from '$app/state';
import AnnouncementPage from '../../../announcements/[announcementId]/+page.svelte';
import EventDetailPage from '../../../events/[eventId]/+page.svelte';
import ExpenseDetailPage from '../../../expenses/[expenseId]/+page.svelte';
import PieceDetailPage from '../../../partitions/[pieceId]/+page.svelte';

// The polymorphic loader returns the same data shape the section route would,
// merged with the parent layout's band context, so each section detail renders
// unchanged.
const { data } = $props();

// Opened from the feed: send "back" to the activity feed instead of the section
// list the detail component would default to (matters on mobile, where the pane
// is the whole screen).
const backHref = $derived(`/fanfare/${page.params.slug}/activity`);
</script>

{#if data.kind === 'event'}
	<EventDetailPage {data} {backHref} />
{:else if data.kind === 'expense'}
	<ExpenseDetailPage {data} {backHref} />
{:else if data.kind === 'piece'}
	<PieceDetailPage {data} {backHref} neighbors={false} />
{:else if data.kind === 'announcement'}
	<AnnouncementPage {data} {backHref} />
{:else if data.kind === 'invitation'}
	<InvitationDetail slug={data.slug} back={data.back} />
{/if}
