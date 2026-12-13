<script lang="ts">
import {
    CalendarCheck,
    CalendarPlus,
    CircleCheck,
    CircleX,
    Megaphone,
    Music,
    ReceiptEuro,
    Sparkles,
    Star,
    TriangleAlert,
    UserMinus,
    UserPlus,
} from '@lucide/svelte';
import AttendanceChip from '#lib/components/AttendanceChip.svelte';
import AttendanceCycleButton from '#lib/components/AttendanceCycleButton.svelte';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import Tooltip from '#lib/components/Tooltip.svelte';
import { eventLabelWithDay } from '#lib/eventTypes.ts';
import { featureAvailable } from '#lib/features.ts';
import {
    formatAmount,
    formatFullDateTime,
    formatRelative,
} from '#lib/format.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { userFanfares } from '#lib/stores/auth.ts';
import { morphToDetail } from '#lib/view-transition.ts';

interface ActivityEntry {
    id: string;
    type: string;
    created_at: string;
    target_type: string | null;
    target_id: string | null;
    payload: {
        actor_name?: string;
        subject?: string;
        excerpt?: string;
        /** The board's note on a settled claim, as plain text. */
        note?: string;
        amount?: number;
        member_name?: string;
        event_name?: string | null;
        event_group_name?: string | null;
        event_type?: string | null;
        event_start?: string;
        event_all_day?: boolean;
    };
    fanfare_name: string;
    fanfare_slug: string;
    fanfare_logo: string | null;
    my_status: string | null;
    is_new: boolean;
    /** On an event that took place, the claims on it the reader can see.
     *  Absent from servers that predate it. */
    claim_count?: number | null;
}

interface Props {
    item: ActivityEntry;
    showBand?: boolean;
    currentActivityId?: string;
    /** The feed owns the cache entry this row reads, so it applies the
     *  optimistic attendance change; patching `item` here would not re-render. */
    onStatusChange: (eventId: string, status: string | null) => void;
}

let {
    item,
    showBand = true,
    currentActivityId,
    onStatusChange,
}: Props = $props();

const ICONS: Record<string, typeof CalendarPlus> = {
    FANFARE_CREATED: Sparkles,
    EVENT_CREATED: CalendarPlus,
    EVENT_CONFIRMED: CircleCheck,
    EVENT_CANCELLED: CircleX,
    EVENT_HELD: CalendarCheck,
    EVENT_BECAME_PLAYABLE: CircleCheck,
    EVENT_BECAME_UNPLAYABLE: TriangleAlert,
    PIECE_ADDED: Music,
    ANNOUNCEMENT_PUBLISHED: Megaphone,
    EXPENSE_SUBMITTED: ReceiptEuro,
    EXPENSE_REIMBURSED: CircleCheck,
    EXPENSE_REFUSED: CircleX,
    MEMBER_JOINED: UserPlus,
    MEMBER_LEFT: UserMinus,
    BOARD_GRANTED: Star,
    BOARD_REVOKED: Star,
    BOARD_DECLINED: CircleX,
};

// Full class strings (Tailwind needs literals) keyed by type.
const TINTS: Record<string, string> = {
    FANFARE_CREATED: 'bg-primary-500/15 text-primary-800-200',
    EVENT_CREATED: 'bg-primary-500/15 text-primary-800-200',
    EVENT_CONFIRMED: 'bg-success-500/25 text-success-700-300',
    EVENT_CANCELLED: 'bg-error-500/15 text-error-600-400',
    EVENT_HELD: 'bg-secondary-500/15 text-secondary-600-400',
    EVENT_BECAME_PLAYABLE: 'bg-success-500/25 text-success-700-300',
    EVENT_BECAME_UNPLAYABLE: 'bg-warning-500/25 text-warning-700-300',
    PIECE_ADDED: 'bg-secondary-500/15 text-secondary-600-400',
    ANNOUNCEMENT_PUBLISHED: 'bg-primary-500/15 text-primary-800-200',
    EXPENSE_SUBMITTED: 'bg-warning-500/25 text-warning-700-300',
    EXPENSE_REIMBURSED: 'bg-success-500/25 text-success-700-300',
    EXPENSE_REFUSED: 'bg-error-500/15 text-error-600-400',
    MEMBER_JOINED: 'bg-success-500/25 text-success-700-300',
    MEMBER_LEFT: 'bg-surface-300-700/50 text-surface-600-400',
    BOARD_GRANTED: 'bg-primary-500/15 text-primary-800-200',
    BOARD_REVOKED: 'bg-surface-300-700/50 text-surface-600-400',
    BOARD_DECLINED: 'bg-surface-300-700/50 text-surface-600-400',
};

const Icon = $derived(ICONS[item.type]);
const text = $derived(label(item));
const tint = $derived(
    TINTS[item.type] ?? 'bg-surface-300-700/50 text-surface-600-400',
);

/** What an entry is about. An event entry reads the event as it is now; the
 *  others carry their subject. */
function subjectOf(entry: ActivityEntry): string {
    const p = entry.payload;
    return entry.target_type === 'EVENT' && p.event_start
        ? eventLabelWithDay({
              name: p.event_name,
              event_type: p.event_type,
              group: p.event_group_name ? { name: p.event_group_name } : null,
              start_date: p.event_start,
              all_day: p.event_all_day,
          })
        : entry.target_type === 'EXPENSE' && !p.subject
          ? // A claim without a category reads as nothing on the server.
            m.expenses_noCategory()
          : (p.subject ?? '');
}

function label(entry: ActivityEntry): string {
    const p = entry.payload;
    const actor = p.actor_name ?? '';
    const subject = subjectOf(entry);
    const member = p.member_name ?? '';
    switch (entry.type) {
        case 'FANFARE_CREATED':
            return m.activity_fanfareCreated({ actor });
        case 'EVENT_CREATED':
            return m.activity_eventCreated({ actor, subject });
        case 'EVENT_CONFIRMED':
            return m.activity_eventConfirmed({ subject });
        case 'EVENT_CANCELLED':
            return m.activity_eventCancelled({ subject });
        case 'EVENT_HELD':
            return m.activity_eventHeld({ subject });
        case 'EVENT_BECAME_PLAYABLE':
            return m.activity_eventBecamePlayable({ subject });
        case 'EVENT_BECAME_UNPLAYABLE':
            return m.activity_eventBecameUnplayable({ subject });
        case 'PIECE_ADDED':
            return m.activity_pieceAdded({ actor, subject });
        case 'ANNOUNCEMENT_PUBLISHED':
            return m.activity_announcementPublished({ actor });
        case 'EXPENSE_SUBMITTED':
            return m.activity_expenseSubmitted({ actor, subject });
        case 'EXPENSE_REIMBURSED':
            return m.activity_expenseReimbursed({ subject });
        case 'EXPENSE_REFUSED':
            return m.activity_expenseRefused({ subject });
        case 'MEMBER_JOINED':
            return m.activity_memberJoined({ member });
        case 'MEMBER_LEFT':
            return m.activity_memberLeft({ member });
        case 'BOARD_GRANTED':
            return m.activity_boardGranted({ member });
        case 'BOARD_REVOKED':
            return m.activity_boardRevoked({ member });
        case 'BOARD_DECLINED':
            return m.activity_boardDeclined({ member });
        default:
            return '';
    }
}

function targetHref(entry: ActivityEntry): string | null {
    const s = entry.fanfare_slug;
    const id = entry.target_id;
    // Open the item in the activity pane so the feed stays the master. In the
    // aggregated feed the scope is "all" and ?f carries the band; in a mono feed
    // we stay in-band. The pane routes to the right detail by target type.
    const scope = showBand ? ALL_SCOPE : s;
    // ?a carries the feed entry id so exactly the clicked row stays highlighted
    // (?f, present only in the aggregated feed, carries the band).
    const query = showBand ? `?f=${s}&a=${entry.id}` : `?a=${entry.id}`;
    const detail = (type: string) =>
        `/fanfare/${scope}/activity/${type}/${id}${query}`;
    switch (entry.target_type) {
        case 'EVENT':
            return detail('event');
        case 'PIECE':
            return detail('piece');
        case 'ANNOUNCEMENT':
            return detail('announcement');
        case 'EXPENSE':
            return detail('expense');
        case 'MUSICIAN':
            // Member/board activities leave the feed for the band's members
            // page (no in-pane view); always the real slug, never "all".
            return `/fanfare/${s}/settings/members`;
        default:
            return null;
    }
}

const href = $derived(targetHref(item));
const selected = $derived(!!currentActivityId && item.id === currentActivityId);
const showAttendance = $derived(
    item.type === 'EVENT_CREATED' && !!item.target_id,
);
const isExpense = $derived(item.type.startsWith('EXPENSE_'));
const isHeld = $derived(item.type === 'EVENT_HELD' && !!item.target_id);
// Only those who were there get the shortcut, the board included: the board
// reaches any event's claims from the expenses section. Once the event has
// claims the reader can see, it opens them, and a new one is filed from there.
const claimCount = $derived(item.claim_count ?? 0);
const expenseHref = $derived.by(() => {
    if (!isHeld || item.my_status !== 'PRESENT') return null;
    const band = $userFanfares.find((f) => f.slug === item.fanfare_slug);
    if (!band || !featureAvailable(band, 'expenses')) return null;
    const base = `/fanfare/${item.fanfare_slug}/expenses`;
    return claimCount > 0
        ? `${base}/by-event/${item.target_id}`
        : `${base}/new?event=${item.target_id}`;
});
</script>

{#snippet body()}
	<div class="relative shrink-0">
		<span class="w-10 h-10 rounded-full grid place-items-center {tint}">
			<Icon size={18} />
		</span>
		{#if item.is_new}
			<span class="absolute -top-0.5 -right-0.5 size-2.5 rounded-full bg-primary-500 border-2 border-surface-50-950" aria-hidden="true"></span>
			<span class="sr-only">{m.activity_new()}</span>
		{/if}
		{#if showBand}
			<BandAvatar
				logo={item.fanfare_logo}
				name={item.fanfare_name}
				size={20}
				class="absolute -right-1 -bottom-1 border-2 border-surface-50-950"
			/>
		{/if}
	</div>
	<div class="min-w-0 flex-1">
		<p class="text-sm">
			{text}
			{#if isExpense && item.payload.amount != null}
				<span class="font-semibold tabular-nums">· {formatAmount(item.payload.amount)}</span>
			{/if}
			{#if isHeld}
				<AttendanceChip status={item.my_status} />
			{/if}
		</p>
		<p class="text-xs text-surface-500 mt-0.5">
			{showBand ? `${item.fanfare_name} · ` : ''}<!-- The exact date on hover. The row's link covers the whole row, so the
			     date sits above it to be hovered, as a link to the same place:
			     a click on it still opens the item. That copy of the row's link is
			     hidden from assistive tech, which already has the row's. -->
			{#snippet stamp()}
				<time datetime={item.created_at}>{formatRelative(item.created_at)}</time>
			{/snippet}
			<Tooltip label={formatFullDateTime(item.created_at)}>
				{#snippet trigger(attributes)}
					{#if href}
						<a {...attributes} {href} tabindex={-1} aria-hidden="true" class="relative z-10">{@render stamp()}</a>
					{:else}
						<span {...attributes}>{@render stamp()}</span>
					{/if}
				{/snippet}
			</Tooltip>
		</p>
		{#if item.type === 'ANNOUNCEMENT_PUBLISHED' && item.payload.excerpt}
			<p class="text-sm text-surface-600-400 line-clamp-2 mt-1">{item.payload.excerpt}</p>
		{:else if item.type === 'EXPENSE_REIMBURSED' && item.payload.note}
			<p class="text-sm text-surface-600-400 line-clamp-2 mt-1">{item.payload.note}</p>
		{/if}
	</div>
	{#if showAttendance}
		<!-- Right-side round cycle button, matching the events master list. -->
		<div class="relative z-10 shrink-0 self-center">
			<AttendanceCycleButton
				currentStatus={item.my_status}
				fanfareSlug={item.fanfare_slug}
				eventId={item.target_id ?? ''}
				onStatusChange={(status) => onStatusChange(item.target_id ?? '', status)}
			/>
		</div>
	{:else if expenseHref}
		<!-- With claims, the button writes how many: a badge would read as
		     something to attend to. -->
		<a
			href={expenseHref}
			class="relative z-10 shrink-0 self-center h-12 min-w-12 rounded-full flex items-center justify-center gap-1.5 bg-primary-500/20 text-primary-800-200 button-press {claimCount > 0 ? 'px-4' : ''}"
			aria-label={claimCount > 0
				? m.activity_viewExpenses({ count: claimCount, event: subjectOf(item) })
				: m.activity_claimExpense({ event: subjectOf(item) })}
		>
			<ReceiptEuro size={20} aria-hidden="true" />
			{#if claimCount > 0}
				<span class="text-sm font-semibold tabular-nums" aria-hidden="true">{claimCount}</span>
			{/if}
		</a>
	{/if}
{/snippet}

<div
	use:morphToDetail
	class="relative flex items-start gap-3 rounded-lg border-2 px-3 py-2.5 transition-colors {selected ? 'border-primary-500/30 bg-primary-500/10' : item.is_new ? 'border-transparent bg-primary-500/5' : 'border-transparent'} {href && !selected ? 'hover:not-has-[.button-press:hover]:bg-surface-100-900' : ''}"
>
	{#if href}
		<a
			href={href}
			class="absolute inset-0 rounded-lg row-press"
			aria-label={text}
			aria-current={selected ? 'page' : undefined}
		></a>
	{/if}
	{@render body()}
</div>
