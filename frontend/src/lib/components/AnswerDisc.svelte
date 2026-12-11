<script lang="ts">
import { ATTENDANCE_STYLES } from '#lib/attendance.ts';
import AnswerGlyph from '#lib/components/AnswerGlyph.svelte';

interface Props {
    /** The answer, or null when there is none. */
    status: string | null;
    /** Diameter in px. */
    size?: number;
    /** How a missing answer looks: `ask` invites a tap in the colour of
     *  actions, `open` is a plain grey ring that can still be set (the board
     *  for another musician), `empty` is a dashed ring for an answer the
     *  reader cannot set: someone else's, or one that can no longer change. */
    none?: 'ask' | 'open' | 'empty';
    class?: string;
}

const {
    status,
    size = 40,
    none = 'empty',
    class: className = '',
}: Props = $props();

// Outlined and tinted, in the attendance colours.
const tone = $derived(
    ATTENDANCE_STYLES.find((style) => style.value === status)?.chip ??
        (none === 'ask'
            ? 'border-primary-700-300 text-primary-800-200'
            : none === 'open'
              ? 'border-surface-400-600'
              : 'border-dashed border-surface-400-600'),
);
const glyph = $derived(Math.round(size * 0.45));
</script>

<!-- An answer as a round disc, the same wherever an answer shows: the
     agenda, the attendance table, the event and its musician list. Decorative:
     the button or the text around it says the answer. -->
<span
	class="relative inline-grid shrink-0 place-items-center rounded-full border-2 {tone} {className}"
	style:width="{size}px"
	style:height="{size}px"
	style:font-size="{glyph}px"
	aria-hidden="true"
>
	<AnswerGlyph {status} size={glyph} strokeWidth={2.5} />
</span>
