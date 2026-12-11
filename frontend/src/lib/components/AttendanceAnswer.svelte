<script lang="ts">
import { attendanceLabel, playsAt } from '#lib/attendance.ts';
import AnswerGlyph from '#lib/components/AnswerGlyph.svelte';
import { instrumentKindLabel } from '#lib/instruments.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** The answer, or null when there is none. */
    status: string | null;
    /** The instrument of the answer, when it is not the musician's main one. */
    instrumentKind?: string | null;
    /** Marks the element with the answer for the tests. Off for an answer
     *  that is not the row's own, such as one to another band's event. */
    marked?: boolean;
}

const { status, instrumentKind = null, marked = true }: Props = $props();

const TONES: Record<string, string> = {
    PRESENT: 'text-success-700-300',
    MAYBE: 'text-warning-700-300',
    ABSENT: 'text-error-700-300',
};
const tone = $derived(TONES[status ?? ''] ?? 'text-surface-600-400');
const label = $derived(attendanceLabel(status ?? 'NOT_ANSWERED'));
const instrument = $derived(
    playsAt(status) ? instrumentKindLabel(instrumentKind) : '',
);
</script>

<!-- An answer that can no longer change, as an icon and a word: an event over,
     or another band's event in a clash. The word says it, so the colour is
     never the only cue. -->
<span
	class="inline-flex items-center gap-1 font-semibold whitespace-nowrap {tone}"
	data-status={marked ? (status ?? 'NOT_ANSWERED') : undefined}
>
	<AnswerGlyph {status} strokeWidth={2.5} />
	{instrument ? m.events_statusOnInstrument({ status: label, instrument }) : label}
</span>
