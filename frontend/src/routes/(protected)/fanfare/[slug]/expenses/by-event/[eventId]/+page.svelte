<script lang="ts">
import { CalendarDays, Plus, ReceiptEuro } from '@lucide/svelte';
import type { QueryKey } from '@tanstack/svelte-query';
import { CLAIM_GRID, CLAIM_SECTION } from '#lib/claim-grid.ts';
import ClaimTable from '#lib/components/ClaimTable.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import type { ExpenseItem } from '#lib/components/ExpenseList.svelte';
import Fab from '#lib/components/Fab.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PaneCreate from '#lib/components/PaneCreate.svelte';
import { createDetailQuery } from '#lib/detail-query.svelte.ts';
import { DRILL_DOWN_STATUSES } from '#lib/expenses.ts';
import { formatDay } from '#lib/format.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { userFanfares } from '#lib/stores/auth.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { page } from '$app/state';

interface Props {
    data: {
        fanfare: { slug: string };
        claims: ExpenseItem[];
        /** The list's cache entry and API path, which the page watches. */
        queryKey: QueryKey;
        path: string;
        eventName: string;
        /** The event's day, or empty when the event could not be read. */
        eventDay: string;
        /** The page lists the claims with no event. */
        noEvent: boolean;
    };
    preview?: boolean;
}

let { data, preview = false }: Props = $props();

// fanfareSlug is the real band (from ?f in "all" scope); scopeSlug is what
// navigation stays within.
const fanfareSlug = $derived(data.fanfare.slug);
const isAll = $derived(page.params.slug === ALL_SCOPE);
const scopeSlug = $derived(page.params.slug);
// A member reaches this page from the activity feed, and the server sends them
// their own claims only. As in the expenses layout, the band's own musician
// says who is on its board, and the bands list does in the "all" scope.
const isBoard = $derived(
    isAll
        ? ($userFanfares.find((f) => f.slug === fanfareSlug)?.is_board ?? false)
        : (page.data.musician?.is_board ?? false),
);
// The events directory is the board's: a member goes back to their claims.
const backHref = $derived(
    isBoard
        ? `/fanfare/${scopeSlug}/expenses/by-event`
        : `/fanfare/${scopeSlug}/expenses`,
);
const eventHref = $derived(
    isAll
        ? `/fanfare/all/events/${page.params.eventId}?f=${fanfareSlug}`
        : `/fanfare/${fanfareSlug}/events/${page.params.eventId}`,
);
/** A claim of this list. For the board, its address carries the list's
 *  filters, so the swipe from it stays in this list, in the order shown:
 *  pending first. A member swipes through their own claims, the list beside
 *  this page. */
function claimHref(id: string): string {
    const params = new URLSearchParams();
    if (isAll) params.set('f', fanfareSlug);
    if (!isBoard) {
        const query = params.size > 0 ? `?${params}` : '';
        return `/fanfare/${isAll ? 'all' : fanfareSlug}/expenses/${id}${query}`;
    }
    params.set('view', 'event');
    params.set('event_id', page.params.eventId ?? '');
    params.set('status', DRILL_DOWN_STATUSES);
    return `/fanfare/${isAll ? 'all' : fanfareSlug}/expenses/${id}?${params}`;
}
// Watch the entry the load filled: the refreshed list replaces a cached one on
// screen, and a list no longer ours to read (403) sends the reader back.
const query = createDetailQuery(
    () => ({
        queryKey: data.queryKey,
        path: data.path,
        initial: { items: data.claims },
    }),
    () => ({ href: backHref, enabled: !preview }),
);
const claims = $derived(query.data.items);
const eventName = $derived(data.eventName);

// Add a claim to this event, as the floating button does on a phone. The form
// lives in the concrete band, not the "all" scope.
const newExpenseHref = $derived(
    `/fanfare/${fanfareSlug}/expenses/new?event=${page.params.eventId}`,
);
// The way to the event is a header button, as on a claim's page: a clickable
// title is not a pattern the app uses.
// The claims with no event have no event to go to.
const noEvent = $derived(data.noEvent);
const headerActions: HeaderAction[] = $derived([
    ...(noEvent
        ? []
        : [
              {
                  icon: CalendarDays,
                  label: m.expenses_seeEvent(),
                  href: eventHref,
                  primary: true,
                  offlineSafe: true,
              },
          ]),
    { icon: Plus, label: m.expenses_newExpense(), href: newExpenseHref },
]);

// A member's own claims: their name on each would only repeat them, and the
// share stays out of a musician's own history. The claims with no event each
// have their own day.
const claimContext = $derived((c: ExpenseItem) =>
    [
        isBoard ? c.musician_name : '',
        noEvent && c.spent_on ? formatDay(c.spent_on, true) : '',
    ]
        .filter(Boolean)
        .join(' · '),
);

const pending = $derived(claims.filter((c) => c.status === 'PENDING'));
const settled = $derived(claims.filter((c) => c.status !== 'PENDING'));
// A member sees their own claims only, so the empty message is about theirs.
const emptyMessage = $derived(
    noEvent
        ? m.expenses_noUnattachedClaims()
        : isBoard
          ? m.expenses_noEventClaims()
          : m.expenses_noOwnEventClaims(),
);
const title = $derived(
    data.eventDay ? `${eventName} · ${data.eventDay}` : eventName,
);
</script>

<svelte:head>
	{#if !preview}
		<title>{eventName} - {m.expenses_heading()} - Fanfaron</title>
	{/if}
</svelte:head>

{#if !preview}
	<PageHeader {title} actions={headerActions} backHref={backHref} />
{/if}

{#if claims.length === 0}
	<!-- The button to file a claim sits under the message. On a phone, the
	     floating button would repeat it, so it only shows once there is a
	     claim. From 840 the header keeps its own button, as on the expenses
	     page. -->
	<EmptyState icon={ReceiptEuro} message={emptyMessage}>
		{#if !preview}
			<PaneCreate href={newExpenseHref} label={m.expenses_newExpense()} />
		{/if}
	</EmptyState>
{:else}
	<section class="@container">
		<!-- Read only: the board reimburses one person at a time, from the
		     musician's page. Each claim opens its own page. One grid for both
		     cards, so their columns line up. A member sees their own claims. -->
		<div class="{CLAIM_GRID} gap-y-2">
			{#if pending.length > 0}
				<p class={CLAIM_SECTION}>{m.expenses_pendingSection()}</p>
				<ClaimTable claims={pending} href={(c) => claimHref(c.id)} context={claimContext} share={isBoard} />
			{/if}
			{#if settled.length > 0}
				<p class="{CLAIM_SECTION} {pending.length > 0 ? 'mt-4' : ''}">{m.expenses_settledSection()}</p>
				<ClaimTable claims={settled} href={(c) => claimHref(c.id)} context={claimContext} share={isBoard} total />
			{/if}
		</div>
	</section>

	{#if !preview}
		<Fab href={newExpenseHref} label={m.expenses_newExpense()} />
	{/if}
{/if}
