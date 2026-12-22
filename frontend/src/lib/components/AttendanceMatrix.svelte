<script lang="ts" module>
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';

// The shape of the table skeleton, `matrixSkeleton` below. The musicians
// come with the first page, so the skeleton shows enough columns to fill the
// screen, in sections like the instruments. It has enough rows for a tall
// desktop screen.
const SKELETON_SECTIONS = [4, 3, 5, 4, 4, 4];
const SKELETON_ROWS = 22;
const SKELETON_COLUMNS = SKELETON_SECTIONS.flatMap((count, section) =>
    Array.from({ length: count }, (_, i) => section > 0 && i === 0),
);

export { matrixSkeleton };
</script>

<script lang="ts">
import { MutationObserver, type QueryKey } from '@tanstack/svelte-query';
import { type Snippet, tick, untrack } from 'svelte';
import { fitNameLength } from '#lib/actions/fitNameLength.ts';
import { AgendaScroll, agendaMonths } from '#lib/agenda.svelte.ts';
import { attendanceLabel } from '#lib/attendance.ts';
import AnswerDisc from '#lib/components/AnswerDisc.svelte';
import EventStatusTag from '#lib/components/EventStatusTag.svelte';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import TodayChip from '#lib/components/TodayChip.svelte';
import TodayMark from '#lib/components/TodayMark.svelte';
import { isOver, listDay } from '#lib/eventDates.ts';
import {
    type GroupBlock,
    type GroupRef,
    gatherGroups,
} from '#lib/event-groups.ts';
import { eventLabel, shownType } from '#lib/eventTypes.ts';
import {
    answerInTables,
    showAnswer,
    showAnswerInEventLists,
    showAnswerInTables,
} from '#lib/feed-answers.ts';
import { tapHaptic } from '#lib/haptics.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { FIRST_ENDED_PAGE } from '#lib/list-sources.ts';
import { openMemberPeek } from '#lib/member-peek.svelte.ts';
import {
    ANSWER_KEY,
    attendanceOptions,
    boardAttendanceOptions,
    showAnswerAtOnce,
} from '#lib/mutations/attendance.ts';
import { writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { queryClient, family } from '#lib/query.ts';
import { offline } from '#lib/stores/network.ts';
import { readOnlyBand } from '#lib/stores/readOnlyBand.ts';

interface InstrumentInfo {
    id: string;
    name: string;
}

interface MusicianInfo {
    id: string;
    name: string;
    instrument_id: string | null;
    instrument_kind: string | null;
}

interface EventInfo {
    id: string;
    name: string | null;
    start_date: string;
    all_day: boolean;
    confirmation_status: string;
    event_type: string | null;
    /** The festival, weekend or tour the event is part of. */
    group?: GroupRef | null;
}

/** One side of today, as far as its pages go. */
export interface TableSide {
    /** More pages to load. */
    more: boolean;
    loading: boolean;
    /** The last page failed: a line offers to load it again. */
    failed: boolean;
    load: () => void;
}

interface Props {
    fanfareSlug: string;
    currentMusicianId: string;
    isBoard: boolean;
    instruments: InstrumentInfo[];
    musicians: MusicianInfo[];
    /** The events over, in time order, above the Today mark. */
    above: EventInfo[];
    /** The others, below it. */
    below: EventInfo[];
    older: TableSide;
    later: TableSide;
    /** Changes with the filters: the table opens on today again. */
    filtersKey: string;
    /** The queries of the two sides. Going back to today keeps only their
     *  first pages, as when the table opens. */
    pageKeys: QueryKey[];
    /** What a side says when the filters leave it empty. */
    noneAbove: Snippet;
    noneBelow: Snippet;
    /** The answers, by `eventId:musicianId`. No entry means no answer. A tap
     *  changes them in the query cache, which the page reads. */
    attendances: Record<string, string>;
    /** While the columns of old filters show: a tap changes nothing, as the
     *  answer would not show until the new columns come. */
    paused?: boolean;
}

let {
    fanfareSlug,
    currentMusicianId,
    isBoard,
    instruments,
    musicians,
    above,
    below,
    older,
    later,
    filtersKey,
    pageKeys,
    noneAbove,
    noneBelow,
    attendances,
    paused = false,
}: Props = $props();

const CYCLE = ['NOT_ANSWERED', 'PRESENT', 'MAYBE', 'ABSENT'] as const;
// One's own answer never goes back to none, as on the answer button: taking it
// back would drop its comment and instrument. The board can still clear
// someone else's.
const OWN_CYCLE = ['PRESENT', 'MAYBE', 'ABSENT'] as const;

// The tint of each answer: the outlined disc of the agenda and the event.
// The glyph and the words come from the shared answer helpers, as in the list.
/** The events by month, as in the list: the day at the head of a row does not
 *  say the month. The Today mark is a row between the two sides. */
const months = $derived(gatherGroups(agendaMonths(above, below)));
/** A column on the left holds the groups' names, when some show. */
const hasGroups = $derived(
    months.some((month) =>
        month.entries.some((entry) => entry.kind === 'group'),
    ),
);
/** The row the table opens on: the first event not over. */
const openingId = $derived(below[0]?.id ?? null);
/** The columns, for a row across the whole table. */
const columns = $derived(musicians.length + (hasGroups ? 2 : 1));

// --- The agenda: it opens on today, older events load near the top, and the
// rows on screen stay put while they come in above. ---
let box: HTMLElement | undefined = $state();
let head: HTMLElement | undefined = $state();
let body: HTMLElement | undefined = $state();
// What stays stuck at the top of the rows: the head of the table. As in the
// list, the table opens with the Today mark just above the rows on screen.
const agenda = new AgendaScroll(() => box ?? null, stuckHead);

/** How far what is stuck reaches down the box: the head, and the month under
 *  it, as in the list. */
function stuckHead(): number {
    const month = body?.querySelector<HTMLElement>('.matrix-month-cell');
    return headBottom() + (month?.getBoundingClientRect().height ?? 0);
}

/** Where the head ends, up to the top of its bottom border. Its name row
 *  sticks 1 px into the instrument row, so it ends 1 px above the head's
 *  height, and its height has fractions that offsetHeight rounds away. Off by
 *  either, the rows open a pixel or two below the head. */
function headBottom(): number {
    const names = head?.querySelectorAll('tr')[1];
    if (!names) return head?.offsetHeight ?? 0;
    // The first row opens under the head's border, not below it. Otherwise
    // the border of the month row above it lands on the same line, and peeks
    // out under the head: the line looks twice as thick until the reader
    // scrolls.
    const cell = names.querySelector('th');
    const border = cell
        ? parseFloat(getComputedStyle(cell).borderBottomWidth)
        : 0;
    return (
        instrumentRowHeight - 1 + names.getBoundingClientRect().height - border
    );
}

// Where the month sticks: the same measure as the agenda's, fractions
// included. Measured again when a row of the head changes height.
const monthTop = $derived.by(() => {
    void instrumentRowHeight;
    void namesRowHeight;
    return headBottom();
});

let topNear = $state(false);
let bottomNear = $state(false);
// After the first few, older events load a screen ahead.
const topMargin = $derived(
    above.length > FIRST_ENDED_PAGE ? '100% 0px 0px 0px' : '0px 0px 0px 0px',
);
// On the way back to today, a page would land after the jump.
$effect(() => {
    if (agenda.returning) return;
    if (topNear && older.more && !older.loading && !older.failed) older.load();
});
$effect(() => {
    if (agenda.returning) return;
    if (bottomNear && later.more && !later.loading && !later.failed)
        later.load();
});

let restore: (() => void) | null = null;
$effect.pre(() => {
    void above;
    untrack(() => {
        restore = body ? agenda.holdPlace(body) : null;
    });
});
$effect(() => {
    void above;
    untrack(() => {
        restore?.();
        restore = null;
    });
});
// Rows that come in below take the place of the room left under the table.
$effect(() => {
    void below;
    untrack(() => agenda.trimRoom(body));
});

/** Back to today, and to the table as it opens. */
function backToToday() {
    return agenda.backToToday(body, pageKeys);
}

let opened = $state(false);
$effect(() => {
    void filtersKey;
    // The columns of the old filters may show while the new ones load: today
    // is found among the new ones.
    if (paused) return;
    untrack(() => {
        tick().then(async () => {
            await agenda.toToday(body);
            opened = true;
        });
    });
});

function canEdit(musicianId: string): boolean {
    return isBoard || musicianId === currentMusicianId;
}

function getStatus(eventId: string, musicianId: string): string {
    return attendances[`${eventId}:${musicianId}`] ?? 'NOT_ANSWERED';
}

/** The answer a tap on a cell gives next. */
function nextStatus(current: string, mine: boolean): string {
    const cycle: readonly string[] = mine ? OWN_CYCLE : CYCLE;
    return cycle[(cycle.indexOf(current) + 1) % cycle.length];
}

// Offline, or in a band that is read-only, the cells are announced as read
// only. Not dimmed as the other blocked controls are: the table is still how
// the answers are read. A tap still says why nothing changes.
const writesOff = $derived($offline || $readOnlyBand !== null);

/** Change a cell's answer to the next one. The answer shows at once, and the
 *  previous one comes back if the server refuses it. The write is retried.
 *  The answers to one cell go out one at a time. */
function handleCellClick(eventId: string, musicianId: string) {
    if (writesBlocked()) return;
    const mine = musicianId === currentMusicianId;
    // Read from the cache, not from the table on screen: the filters may
    // change before the server answers, and the previous answer must come
    // from the same place.
    const current = () => answerInTables(eventId, musicianId);
    const status = nextStatus(current(), mine);
    const atOnce = {
        ...showAnswerAtOnce<unknown, { status: string }>(
            current,
            (shown) => {
                const answer = shown === 'NOT_ANSWERED' ? null : shown;
                if (mine) {
                    // My answer shows in the lists and the feed as well as in
                    // the tables, as when given from the list.
                    showAnswerInEventLists(eventId, answer);
                    showAnswer(eventId, answer);
                } else {
                    showAnswerInTables(eventId, musicianId, answer);
                }
            },
            m.matrix_updateError,
        ),
        // An open event counts the answers. The event lists show only mine,
        // which is already there.
        meta: { invalidates: [family('event')] },
    };
    tapHaptic();
    if (mine) {
        send(
            new MutationObserver(queryClient, {
                ...attendanceOptions(fanfareSlug, eventId),
                ...atOnce,
                mutationKey: [...ANSWER_KEY, eventId],
            }),
            { status },
        );
    } else {
        send(
            new MutationObserver(queryClient, {
                ...boardAttendanceOptions(fanfareSlug, eventId, musicianId),
                ...atOnce,
                mutationKey: [...ANSWER_KEY, eventId, musicianId],
            }),
            { musicianId, status },
        );
    }
}

/** Send a tap's answer. A failure shows as a toast. Once the answer is
 *  settled, the observer lets go of it, so the cache can drop it. */
function send<TData, TVars, TContext>(
    observer: MutationObserver<TData, Error, TVars, TContext>,
    answer: TVars,
) {
    observer
        .mutate(answer)
        .catch(() => {})
        .finally(() => observer.reset());
}

function handleKeydown(e: KeyboardEvent, eventId: string, musicianId: string) {
    if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        handleCellClick(eventId, musicianId);
    }
}

// Group musicians by instrument for colspan headers
interface InstrumentGroup {
    id: string | null;
    kind: string | null;
    name: string;
    count: number;
}

let instrumentGroups: InstrumentGroup[] = $derived.by(() => {
    const groups: InstrumentGroup[] = [];
    let currentGroup: InstrumentGroup | null = null;
    for (const mus of musicians) {
        const instrId = mus.instrument_id;
        if (!currentGroup || currentGroup.id !== instrId) {
            currentGroup = {
                id: instrId,
                kind: mus.instrument_kind ?? null,
                name:
                    instrumentKindLabel(mus.instrument_kind) ||
                    m.matrix_noInstrument(),
                count: 0,
            };
            groups.push(currentGroup);
        }
        currentGroup.count++;
    }
    return groups;
});

// Indices of musicians that start a new instrument group (for separators)
let instrumentRowHeight = $state(0);
// The height of the names row below it. The month sticks where the head ends.
let namesRowHeight = $state(0);

// Column highlight on hover (web only)
let hoveredCol: number | null = $state(null);

let instrumentStartIndices: Set<number> = $derived.by(() => {
    const starts = new Set<number>();
    let prevInstrId: string | null | undefined;
    for (let i = 0; i < musicians.length; i++) {
        if (musicians[i].instrument_id !== prevInstrId) {
            starts.add(i);
            prevInstrId = musicians[i].instrument_id;
        }
    }
    return starts;
});
</script>

<!-- Across the whole table, its content kept within the box while the table
     scrolls sideways: as wide as the table, or as the box when the table is
     wider. A narrow table sits in the middle of the box. -->
{#snippet across(content: Snippet)}
    <td colspan={columns} class="p-0">
        <div class="sticky left-0 w-[min(100%,100cqw)] px-2">{@render content()}</div>
    </td>
{/snippet}

<!-- An event's row: its name, then a disc per musician. In a group, the
     first row holds the group's name for all of them. -->
{#snippet eventRow(event: EventInfo, block: GroupBlock<EventInfo> | null, first: boolean)}
    {@const day = listDay(event)}
    {@const cancelled = event.confirmation_status === 'CANCELLED'}
    {@const type = shownType(event)}
    <tr data-agenda-row data-event-row={event.id} {@attach (el) => (event.id === openingId ? agenda.opening(el) : undefined)}>
        {#if hasGroups}
            {#if block && first}
                <!-- The group's name, written upwards beside its events. Beside a
                     part too short for it, only the bar shows, and the name comes
                     on hover. -->
                <th scope="rowgroup" rowspan={block.events.length} class="matrix-group-cell">
                    <a href="/fanfare/{fanfareSlug}/events/groups/{block.group.id}" class="matrix-group-link" title={block.group.name}>
                        <span class={block.events.length > 1 ? 'matrix-group-name' : 'sr-only'}>{block.continued ? m.eventGroups_continued({ name: block.group.name }) : block.group.name}</span>
                    </a>
                </th>
            {:else if !block}
                <td class="matrix-group-cell matrix-group-none"></td>
            {/if}
        {/if}
        <td class="matrix-event-cell bg-surface-50-950 border-b border-surface-200-800">
            <!-- The day leads, as in the list. A confirmed event is the
                 usual case: only the other states get a tag. -->
            <div class="flex items-center gap-1.5 min-w-0">
                <time datetime={event.start_date} class="flex w-8 shrink-0 flex-col items-center leading-tight">
                    <span class="text-[0.625rem] font-semibold text-surface-600-400">{day.weekday}</span>
                    <span class="{day.day.length > 2 ? 'text-xs' : 'text-base'} font-semibold">{day.day}</span>
                </time>
                <div class="min-w-0">
                    <a
                        href="/fanfare/{fanfareSlug}/events/{event.id}"
                        class="block font-medium truncate leading-tight hover:text-primary-800-200 transition-colors {cancelled ? 'text-surface-600-400' : ''}"
                    >
                        {eventLabel(event)}
                    </a>
                    <!-- The type and the tag share the second line, so every
                         row keeps the same height. -->
                    <div class="flex items-center gap-1.5 min-w-0">
                        {#if type}
                            <p class="hidden @lg:block truncate text-xs text-surface-600-400 leading-tight">{type}</p>
                        {/if}
                        <EventStatusTag status={event.confirmation_status} small />
                    </div>
                </div>
            </div>
        </td>
        {#each musicians as mus, mi (mus.id)}
            {@const status = getStatus(event.id, mus.id)}
            {@const editable = cancelled ? isBoard : canEdit(mus.id)}
            {@const mine = mus.id === currentMusicianId}
            <td
                class="matrix-data-cell border-b border-surface-200-800 {mine ? 'bg-primary-500/5 dark:bg-primary-500/10' : ''}"
                class:matrix-group-separator={instrumentStartIndices.has(mi) && mi > 0}
                class:matrix-col-highlight={hoveredCol === mi}
                role="gridcell"
                aria-label={m.matrix_cellLabel({ name: mus.name, event: eventLabel(event), status: attendanceLabel(status) })}
                aria-readonly={!editable || writesOff}
                tabindex={editable ? 0 : -1}
                onclick={() => editable && !paused && handleCellClick(event.id, mus.id)}
                onkeydown={(e) => editable && !paused && handleKeydown(e, event.id, mus.id)}
                onmouseenter={() => hoveredCol = mi}
                onmouseleave={() => hoveredCol = null}
            >
                <!-- The same disc as everywhere else (AnswerDisc). A missing
                     answer: brass in my own column while the event is to
                     come, the answer asked of me; a plain grey ring where I
                     can record it (the board, which also records who came to
                     a cancelled event); dashed where I cannot. A cancelled
                     event shows no empty ring to whoever cannot fill it. -->
                {#if !cancelled || status !== 'NOT_ANSWERED' || editable}
                    <div class="matrix-dot {editable ? 'cursor-pointer active:scale-90 transition-transform' : 'cursor-default'}">
                        <AnswerDisc
                            status={status === 'NOT_ANSWERED' ? null : status}
                            size={28}
                            none={!editable ? 'empty' : mine && !cancelled && !isOver(event) ? 'ask' : 'open'}
                        />
                    </div>
                {/if}
            </td>
        {/each}
    </tr>
{/snippet}

<!-- The first cell of an event row while it loads: the day, then the name. -->
{#snippet eventLoading()}
    <div class="flex items-center gap-1.5 min-w-0">
        <span class="flex w-8 shrink-0 flex-col items-center leading-tight">
            <span class="text-[0.625rem] font-semibold"><TextBar length={3} /></span>
            <span class="text-base font-semibold"><TextBar length={2} /></span>
        </span>
        <div class="min-w-0">
            <span class="block font-medium leading-tight"><TextBar length={6} /></span>
        </div>
    </div>
{/snippet}

<!-- The table while its first page loads. It has the same cells as the
     table, so the rows stay in place when the table replaces it. The rows
     start right under the head, where the loaded table shows the next
     events. The names take the most room a name can take: with short names,
     the loaded head is lower. Pointer events are off, so no row is
     highlighted on hover. -->
{#snippet matrixSkeleton()}
    <div class="@container min-h-0 flex-1 overflow-hidden pointer-events-none -mx-4 medium:mx-0 skeleton-delayed" aria-hidden="true">
        <table class="matrix-table matrix-skeleton text-sm animate-pulse motion-reduce:animate-none">
            <thead>
                <tr>
                    <th class="matrix-corner bg-surface-50-950" rowspan="2"></th>
                    {#each SKELETON_SECTIONS as count, section}
                        <th
                            colspan={count}
                            class="matrix-instrument-cell bg-surface-50-950 text-xs font-semibold border-b border-surface-200-800"
                            class:matrix-group-separator={section > 0}
                        >
                            <TextBar length={8} />
                        </th>
                    {/each}
                </tr>
                <tr>
                    {#each SKELETON_COLUMNS as separated}
                        <th class="matrix-name-cell border-b border-surface-200-800 bg-surface-50-950" class:matrix-group-separator={separated}>
                            <span class="matrix-name-button">
                                <span class="matrix-name-text"><TextBar length={7} /></span>
                            </span>
                        </th>
                    {/each}
                </tr>
            </thead>
            <tbody>
                {#each { length: SKELETON_ROWS } as _}
                    <tr>
                        <td class="matrix-event-cell bg-surface-50-950 border-b border-surface-200-800">
                            {@render eventLoading()}
                        </td>
                        {#each SKELETON_COLUMNS as separated}
                            <td class="matrix-data-cell border-b border-surface-200-800" class:matrix-group-separator={separated}>
                                <div class="matrix-dot rounded-full bg-surface-200-800"></div>
                            </td>
                        {/each}
                    </tr>
                {/each}
            </tbody>
        </table>
    </div>
{/snippet}

<!-- Rows of the table still loading, above or below the rows loaded: the
     day and the name of an event, as in its first column. -->
{#snippet rowsLoading()}
    <SkeletonRows count={2} class="space-y-0.5" rowClass="py-1.5">
        {#snippet row()}
            {@render eventLoading()}
        {/snippet}
    </SkeletonRows>
{/snippet}

<!-- The table scrolls in its own box, which takes the height the page
     column leaves it. The page shows the empty state when both sides are
     empty. -->
<div bind:this={box} {@attach agenda.followScroll} class="@container min-h-0 flex-1 overflow-auto [overflow-anchor:none] -mx-4 medium:mx-0 scrollbar-none" style="-webkit-overflow-scrolling: touch;">
    <table role="grid" class="matrix-table text-sm" class:matrix-with-groups={hasGroups} style="--musicians: {musicians.length}; --month-top: {monthTop}px">
        {#if hasGroups}
            <!-- A fixed layout takes the widths from the first row, where the
                 corner spans the groups' and the events' columns: these say
                 how it splits. -->
            <colgroup>
                <col class="matrix-group-col" />
                <col class="matrix-event-col" />
            </colgroup>
        {/if}
        <thead bind:this={head}>
            <!-- Instrument group row -->
            <tr bind:clientHeight={instrumentRowHeight}>
                <th
                    class="matrix-corner bg-surface-50-950"
                    rowspan="2"
                    colspan={hasGroups ? 2 : 1}
                    aria-label={m.events_heading()}
                ></th>
                {#each instrumentGroups as group, gi}
                    <th
                        colspan={group.count}
                        class="matrix-instrument-cell bg-surface-50-950 text-xs font-semibold text-surface-600-400 text-center border-b border-surface-200-800"
                        class:matrix-group-separator={gi > 0}
                        title={group.name}
                    >
                        <!-- Inline with the name, not wrapped with it: the
                             cell truncates text, and a box around both
                             would be hidden whole. A section of one
                             musician is one column wide: its name would
                             shrink to a letter, so the icon stands alone
                             and the name is for screen readers. -->
                        {#if group.count === 1}
                            <InstrumentIcon kind={group.kind} size={16} class="inline-block align-text-bottom" />
                            <span class="sr-only">{group.name}</span>
                        {:else}
                            <InstrumentIcon
                                kind={group.kind}
                                size={14}
                                class="mr-1 inline-block align-text-bottom"
                            />{group.name}
                        {/if}
                    </th>
                {/each}
            </tr>
            <!-- Musician names row -->
            <tr use:fitNameLength={musicians.map((mus) => mus.name)} bind:clientHeight={namesRowHeight}>
                {#each musicians as mus, mi (mus.id)}
                    {@const isCurrentMusician = mus.id === currentMusicianId}
                    <th
                        class="matrix-name-cell border-b border-surface-200-800 bg-surface-50-950 {isCurrentMusician ? 'matrix-name-cell-current' : ''}"
                        class:matrix-group-separator={instrumentStartIndices.has(mi) && mi > 0}
                        class:matrix-col-highlight={hoveredCol === mi}
                        style="top: {instrumentRowHeight - 1}px"
                        onmouseenter={() => hoveredCol = mi}
                        onmouseleave={() => hoveredCol = null}
                    >
                        <!-- The name opens the member's card, which reads the
                             rest off the member list. The button spans the
                             cell, a wider target than the vertical text. It
                             stays out of the tab order: the grid keeps one
                             tab stop, and the event page offers the card by
                             keyboard. -->
                        <button
                            type="button"
                            tabindex={-1}
                            aria-haspopup="dialog"
                            class="matrix-name-button w-full hover:text-primary-900-100 transition-colors {isCurrentMusician ? 'text-primary-800-200' : ''}"
                            title={mus.name}
                            onclick={() => openMemberPeek(fanfareSlug, { musicianId: mus.id, name: mus.name })}
                        >
                            <span class="matrix-name-text">{mus.name}</span>
                        </button>
                    </th>
                {/each}
            </tr>
        </thead>
        <tbody bind:this={body} data-agenda-fade={agenda.fade}>
            <!-- The top: older events to load, else the start of the agenda. -->
            <tr>
                {#snippet top()}
                    <!-- The top of the rows loaded. The floating Today button
                         shows when the reader reaches it. -->
                    <div {@attach agenda.end} aria-hidden="true"></div>
                    {#if older.failed}
                        <LoadFailure retry={older.load} compact />
                    {:else if older.more}
                        <!-- For the keyboard, which does not scroll to load them. -->
                        <button type="button" class="btn btn-sm preset-tonal sr-only focus:not-sr-only focus:my-2 focus:w-full" onclick={older.load}>
                            {m.events_loadOlder()}
                        </button>
                        <div {@attach agenda.near((near) => (topNear = near), topMargin)} aria-hidden="true"></div>
                        {#if older.loading}
                            {@render rowsLoading()}
                        {/if}
                    {:else if older.loading}
                        {@render rowsLoading()}
                    {:else if above.length > 0}
                        <!-- The start of the agenda: nothing before it. -->
                        <div data-agenda-end="start" aria-hidden="true"></div>
                    {:else}
                        {@render noneAbove()}
                    {/if}
                {/snippet}
                {@render across(top)}
            </tr>
            {#each months as group (group.key)}
                <!-- The month, styled as in the list, on a tinted band: only a
                     background breaks the grid of the table. Its label stays
                     at the left edge while the table scrolls sideways. -->
                <tr>
                    <th scope="rowgroup" colspan={columns} class="matrix-month-cell text-left bg-surface-100-900 border-b border-surface-200-800">
                        <span class="sticky left-0 inline-block px-2 py-1.5 text-sm font-semibold first-letter:uppercase text-surface-950-50">{group.label}</span>
                    </th>
                </tr>
                {#each group.entries as entry (entry.kind === 'event' ? entry.event.id : entry.key)}
                    {#if entry.kind === 'today'}
                        <tr data-agenda-row data-today-mark>
                            {#snippet mark()}
                                <TodayMark day={entry.day} onclick={backToToday} />
                            {/snippet}
                            {@render across(mark)}
                        </tr>
                        {#if below.length === 0 && !later.more}
                            <tr data-agenda-row {@attach agenda.opening}>
                                {@render across(noneBelow)}
                            </tr>
                        {/if}
                    {:else if entry.kind === 'group'}
                        {#each entry.events as member, index (member.id)}
                            {@render eventRow(member, entry, index === 0)}
                        {/each}
                    {:else}
                        {@render eventRow(entry.event, null, false)}
                    {/if}
                {/each}
            {/each}
            <!-- The bottom: later events to load, else the end of the agenda. -->
            <tr>
                {#snippet bottom()}
                    {#if later.failed}
                        <LoadFailure retry={later.load} compact />
                    {:else if later.more}
                        <div {@attach agenda.near((near) => (bottomNear = near), '200px')} aria-hidden="true"></div>
                        {#if later.loading}
                            {@render rowsLoading()}
                        {/if}
                    {:else if below.length > 0}
                        <div data-agenda-end="end" aria-hidden="true"></div>
                    {/if}
                    <!-- The bottom of the rows loaded. -->
                    <div {@attach agenda.end} aria-hidden="true"></div>
                {/snippet}
                {@render across(bottom)}
            </tr>
        </tbody>
    </table>
    <div data-agenda-room style:height="{agenda.room}px" aria-hidden="true"></div>
    <!-- Room for the FAB and the floating Today button, which float on one
         line, so they do not hide the last row. -->
    <div class="h-(--fab-room-over-nav)" aria-hidden="true"></div>
    {#if opened}
        <TodayChip inBox shown={agenda.showsTodayButton} direction={agenda.openingAbove ? 'up' : 'down'} onclick={backToToday} />
    {/if}
</div>

<style>
    .scrollbar-none {
        scrollbar-width: none;
    }
    .scrollbar-none::-webkit-scrollbar {
        display: none;
    }

    /* As wide as its columns, and centred: with few musicians, columns
       stretched across a wide screen put the answers far from their event.
       Wider than the screen, the table scrolls sideways as before. */
    .matrix-table {
        --event-col: 120px;
        --cell-col: 44px;
        width: calc(var(--event-col) + var(--musicians) * var(--cell-col));
        margin-inline: auto;
        table-layout: fixed;
        border-collapse: separate;
        border-spacing: 0;
        --highlight-shadow: inset 0 0 0 100px color-mix(in oklch, var(--color-surface-500) 8%, transparent);
    }

    /* The skeleton has no musicians to count: it fills the screen. As many
       as the columns of SKELETON_SECTIONS. */
    .matrix-skeleton {
        --musicians: 24;
    }

    /* Corner cell: sticky in both directions, highest z-index */
    .matrix-corner {
        width: var(--event-col);
        position: sticky;
        left: 0;
        top: 0;
        z-index: 6;
    }

    @media (min-width: 640px) {
        .matrix-table {
            --event-col: 160px;
            --cell-col: 48px;
        }
    }

    /* A wide screen has room for whole event names. */
    @media (min-width: 1200px) {
        .matrix-table {
            --event-col: 240px;
        }
    }

    /* Instrument group header cells. Above the names row, which slides 1px
       under them (see .matrix-name-cell). */
    .matrix-instrument-cell {
        padding: 6px 4px;
        position: sticky;
        top: 0;
        z-index: 5;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }

    /* Musician name cells */
    .matrix-name-cell {
        padding: 4px 2px;
        vertical-align: bottom;
        text-align: center;
        position: sticky;
        /* top set via inline style: the instruments row's height, 1px less.
           That height is rounded to a whole pixel, and the row may be a
           fraction taller: without the overlap, rows scrolling under the
           head showed through the gap. */
        z-index: 4;
    }

    /* The month sticks under the head, as in the list: the next one covers
       it on its way up. Above the events' column, below the head. The rows'
       heights are rounded to whole pixels: it slides 1px under the head, which
       hides the overlap. */
    .matrix-month-cell {
        position: sticky;
        top: var(--month-top, 0);
        z-index: 3;
    }

    /* light-dark() follows the color-scheme Skeleton sets from the theme, so
       this holds whether the theme follows the system or was picked. */
    .matrix-name-cell-current {
        box-shadow: inset 0 0 0 100px
            light-dark(
                color-mix(in oklch, var(--color-primary-500) 5%, transparent),
                color-mix(in oklch, var(--color-primary-500) 10%, transparent)
            );
    }
    /* Scoped CSS outranks Tailwind's utilities layer, so the weight lives here. */
    .matrix-name-cell-current .matrix-name-text {
        font-weight: 700;
    }

    /* The names read from the bottom up. The text is written horizontally,
       then turned by a quarter. Safari ignores `writing-mode` on a
       `-webkit-box`: with it, the names were horizontal and upside down.
       A turned box takes the same room in the layout as before the turn.
       So the button gets its height from --name-length, not from the text:
       the longest name of the row, set by fitNameLength. */
    .matrix-name-button {
        display: block;
        position: relative;
        height: var(--name-length, 100px);
    }

    /* A long name goes on two lines, at a space or a hyphen, and ends with
       an ellipsis past them. A single word too long for a line breaks
       anywhere: Firefox puts no ellipsis on it, so it would be cut with no
       sign. The two lines take 27px, within the 44px column.
       The text box is as wide as the button is tall. After the turn, the
       text starts at the bottom of the cell. */
    .matrix-name-text {
        position: absolute;
        top: 50%;
        left: 50%;
        width: var(--name-length, 100px);
        transform: translate(-50%, -50%) rotate(-90deg);
        text-align: left;
        font-size: 0.7rem;
        font-weight: 500;
        overflow: hidden;
        white-space: normal;
        overflow-wrap: break-word;
        line-height: 1.2;
        display: -webkit-box;
        -webkit-box-orient: vertical;
        -webkit-line-clamp: 2;
        line-clamp: 2;
    }

    /* Event name column: sticky horizontally */
    .matrix-event-cell {
        padding: 6px 4px;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        position: sticky;
        left: 0;
        z-index: 2;
    }

    @media (min-width: 640px) {
        .matrix-event-cell {
            padding: 6px 8px;
        }
    }

    /* The column of the groups' names, left of the events: a bar beside a
       group's rows, with its name written upwards. */
    /* The groups' column: on a phone, only the bar; from 640px, the name
       too, in a column as wide as the events' days. */
    .matrix-table {
        --group-col: 3px;
    }
    @media (min-width: 640px) {
        .matrix-table {
            --group-col: 2rem;
        }
    }
    .matrix-group-col {
        width: var(--group-col);
    }
    .matrix-event-col {
        width: var(--event-col);
    }
    .matrix-group-cell {
        width: var(--group-col);
        padding: 0;
        position: sticky;
        left: 0;
        z-index: 2;
        background: var(--color-surface-50-950);
    }
    /* Grey like a group in the agenda: brass marks the selection and the
       actions only. */
    th.matrix-group-cell {
        vertical-align: middle;
        background: light-dark(var(--color-surface-100), var(--color-surface-900));
        box-shadow: inset -3px 0 0 light-dark(var(--color-surface-400), var(--color-surface-600));
        border-bottom: 1px solid light-dark(var(--color-surface-200), var(--color-surface-800));
    }
    .matrix-group-none {
        border-bottom: 1px solid light-dark(var(--color-surface-200), var(--color-surface-800));
    }
    /* The whole bar leads to the group's page. */
    .matrix-group-link {
        display: flex;
        align-items: center;
        justify-content: center;
        position: absolute;
        inset: 0;
        overflow: hidden;
    }
    .matrix-group-link:hover {
        background: light-dark(var(--color-surface-200), var(--color-surface-800));
    }
    .matrix-group-name {
        display: inline-block;
        writing-mode: vertical-rl;
        transform: rotate(180deg);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        max-height: 100%;
        font-size: 0.7rem;
        font-weight: 700;
        color: light-dark(var(--color-surface-950), var(--color-surface-50));
    }
    /* No room for the name on a phone: the bar alone, and the name stays for
       screen readers. */
    @media (max-width: 639.98px) {
        th.matrix-group-cell {
            background: light-dark(var(--color-surface-400), var(--color-surface-600));
            box-shadow: none;
        }
        .matrix-group-name {
            position: absolute;
            width: 1px;
            height: 1px;
            overflow: hidden;
            clip-path: inset(50%);
            white-space: nowrap;
        }
    }
    /* With the groups' column, the events' column sticks beside it. */
    .matrix-with-groups .matrix-event-cell {
        left: var(--group-col);
    }
    /* The groups' column adds to the table, rather than taking its width
       from the events' names. */
    .matrix-table.matrix-with-groups {
        width: calc(var(--group-col) + var(--event-col) + var(--musicians) * var(--cell-col));
    }
    .matrix-with-groups .matrix-corner {
        width: calc(var(--group-col) + var(--event-col));
    }

    /* Data cells */
    .matrix-data-cell {
        padding: 0;
        text-align: center;
        vertical-align: middle;
    }

    /* Instrument group separator */
    .matrix-group-separator {
        border-left: 2px solid
            light-dark(var(--color-surface-300), var(--color-surface-700));
    }

    /* Row and column highlight on hover (pointer devices only) */
    @media (hover: hover) {
        .matrix-table tbody tr:hover > .matrix-event-cell,
        .matrix-table tbody tr:hover > .matrix-data-cell,
        td.matrix-col-highlight,
        th.matrix-col-highlight {
            box-shadow: var(--highlight-shadow) !important;
        }
    }

    /* Status dots */
    .matrix-dot {
        display: flex;
        align-items: center;
        justify-content: center;
        width: 28px;
        height: 28px;
        margin: 8px auto;
    }
</style>
