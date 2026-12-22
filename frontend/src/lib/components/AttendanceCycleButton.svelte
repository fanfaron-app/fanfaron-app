<script lang="ts">
import { createMutation } from '@tanstack/svelte-query';
import { attendanceLabel, playsAt } from '#lib/attendance.ts';
import AnswerDisc from '#lib/components/AnswerDisc.svelte';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import { tapHaptic } from '#lib/haptics.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import {
    boardQuickAttendanceOptions,
    quickAttendanceOptions,
} from '#lib/mutations/attendance.ts';
import { writeGuard } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { family } from '#lib/query.ts';

interface Props {
    currentStatus: string | null;
    fanfareSlug: string;
    eventId: string;
    onStatusChange: (status: string | null) => void;
    readonly?: boolean;
    /** Names the event in the accessible label. Worth passing wherever the
     *  button sits away from the event it answers for — the conflicts card
     *  otherwise repeats one label for several other bands' events. */
    eventName?: string;
    /** The instrument of the answer, when it is not the musician's main one:
     *  a small disc on the button shows it. */
    alternateKind?: string | null;
    /** The musician the board answers for. Without it, the button is the
     *  signed-in musician's own answer. */
    musician?: { id: string; name: string };
    /** Diameter in px. The target stays 48 px wide whatever the size. */
    size?: number;
    /** No answer asks for a tap in the colour of actions. Off for the board's
     *  buttons on other musicians' rows: twenty brass rings in a list would
     *  all call for a tap that is not the board's to give. They show a plain
     *  grey ring, as in the attendance table. */
    asks?: boolean;
}

let {
    currentStatus,
    fanfareSlug,
    eventId,
    onStatusChange,
    readonly = false,
    eventName,
    alternateKind = null,
    musician,
    size = 48,
    asks = true,
}: Props = $props();

// Single-tap cycle. `null` (no response) is the entry point only: once answered,
// tapping walks present → maybe → absent → present and never returns to null.
const NEXT: Record<string, string> = {
    PRESENT: 'MAYBE',
    MAYBE: 'ABSENT',
    ABSENT: 'PRESENT',
};

// The instrument shows for a musician who comes, or may come. The answer
// changes here before the list hears back from the server.
const instrument = $derived(
    playsAt(currentStatus) ? instrumentKindLabel(alternateKind) : '',
);
const answer = $derived(attendanceLabel(currentStatus ?? 'NOT_ANSWERED'));
const statusLabel = $derived(
    instrument
        ? m.events_statusOnInstrument({ status: answer, instrument })
        : answer,
);

// Naming the event matters where several buttons sit side by side on a page
// that is about a different event: "My attendance: Present" three times over
// reads as three answers to the page's own event. Another musician's answer
// names the musician instead.
const ariaLabel = $derived.by(() => {
    if (musician) {
        return readonly
            ? m.events_answerOf({ name: musician.name, status: statusLabel })
            : m.events_cycleAnswerOf({
                  name: musician.name,
                  status: statusLabel,
              });
    }
    if (readonly) {
        return eventName
            ? m.events_attendanceFor({ eventName, status: statusLabel })
            : statusLabel;
    }
    return eventName
        ? m.events_cycleAttendanceFor({ eventName, status: statusLabel })
        : m.events_cycleAttendance({ status: statusLabel });
});

// The caller owns the cache entry this button reflects (a list page, a detail),
// so it shows the new status through onStatusChange.
const setStatus = createMutation(() => ({
    ...(musician
        ? boardQuickAttendanceOptions(
              fanfareSlug,
              eventId,
              musician.id,
              () => currentStatus,
              onStatusChange,
          )
        : quickAttendanceOptions(
              fanfareSlug,
              eventId,
              () => currentStatus,
              onStatusChange,
          )),
    // Keep an open event detail (and its Musicians count) in sync with the
    // optimistic list change. Targeted so the event list never tears down.
    meta: { invalidates: [family('event')] },
}));

function cycle(e: MouseEvent) {
    e.preventDefault();
    e.stopPropagation();
    tapHaptic();
    setStatus.mutate({
        status: currentStatus ? NEXT[currentStatus] : 'PRESENT',
    });
}
</script>

<!-- No answer yet asks for a tap in the colour of actions; once the answer can
     no longer change, its absence is a dashed ring that asks nothing. -->
{#snippet disc()}
	<AnswerDisc status={currentStatus} {size} none={readonly ? 'empty' : asks ? 'ask' : 'open'} />
	{#if instrument}
		<!-- The ring is the page's colour, which detaches the disc from the
		     button under it. The label says the instrument. -->
		<span class="separator-ring absolute -right-2 -bottom-2 grid size-7 place-items-center rounded-full bg-surface-200-800 text-surface-950-50" aria-hidden="true">
			<InstrumentIcon kind={alternateKind} size={15} />
		</span>
	{/if}
{/snippet}

{#if readonly}
	<span
		class="relative grid size-12 shrink-0 place-items-center"
		data-status={currentStatus ?? 'NOT_ANSWERED'}
		role="img"
		aria-label={ariaLabel}
	>
		{@render disc()}
	</span>
{:else}
	<button
		use:writeGuard
		type="button"
		class="relative grid size-12 shrink-0 cursor-pointer place-items-center rounded-full button-press"
		data-status={currentStatus ?? 'NOT_ANSWERED'}
		aria-label={ariaLabel}
		onclick={cycle}
	>
		{@render disc()}
	</button>
{/if}
