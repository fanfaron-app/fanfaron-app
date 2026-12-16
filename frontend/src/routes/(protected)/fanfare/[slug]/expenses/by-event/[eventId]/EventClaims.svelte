<script lang="ts">
import { CalendarDays, Plus, ReceiptEuro } from '@lucide/svelte';
import { CLAIM_GRID, CLAIM_SECTION } from '#lib/claim-grid.ts';
import ClaimTable from '#lib/components/ClaimTable.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import type { ExpenseItem } from '#lib/components/ExpenseList.svelte';
import Fab from '#lib/components/Fab.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PaneCreate from '#lib/components/PaneCreate.svelte';
import { DRILL_DOWN_STATUSES } from '#lib/expenses.ts';
import { formatDay } from '#lib/format.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { page } from '$app/state';

interface Props {
    data: {
        fanfare: { slug: string };
        claims: ExpenseItem[];
        eventName: string;
        /** The event's day, or empty when nothing says it. */
        eventDay: string;
        /** The page lists the claims with no event. */
        noEvent: boolean;
    };
    /** The reader is on the band's board, and sees every claim. */
    isBoard: boolean;
    backHref: string;
}

let { data, isBoard, backHref }: Props = $props();

// fanfareSlug is the real band (from ?f in "all" scope).
const fanfareSlug = $derived(data.fanfare.slug);
const isAll = $derived(page.params.slug === ALL_SCOPE);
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
const claims = $derived(data.claims);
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
	<title>{eventName} - {m.expenses_heading()} - Fanfaron</title>
</svelte:head>

<PageHeader {title} actions={headerActions} backHref={backHref} />

{#if claims.length === 0}
	<!-- The button to file a claim sits under the message. On a phone, the
	     floating button would repeat it, so it only shows once there is a
	     claim. From 840 the header keeps its own button, as on the expenses
	     page. -->
	<EmptyState icon={ReceiptEuro} message={emptyMessage}>
		<PaneCreate href={newExpenseHref} label={m.expenses_newExpense()} />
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

	<Fab href={newExpenseHref} label={m.expenses_newExpense()} />
{/if}
