<script lang="ts">
import { ATTENDANCE_STYLES, attendanceLabel } from '#lib/attendance.ts';
import AnswerGlyph from '#lib/components/AnswerGlyph.svelte';
import { tapHaptic } from '#lib/haptics.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { arrowTarget, tabStop } from '#lib/radio-group.ts';

/** The three answers a musician gives for themselves, as a connected button
 *  group (MD3): three segments side by side, the chosen one tinted and
 *  outlined in the answer's colour. Each shows the answer's glyph alone: the
 *  round disc would be a second outline inside the segment's. The glyph sits
 *  beside the label, or above it in all three segments when one label does
 *  not fit beside it: at 360 px, "Anwesend" or "Aanwezig" does not.
 *
 *  Presentational: the caller owns the write. */

interface Props {
    value: string | null;
    onchange: (status: string) => void;
    disabled?: boolean;
}

let { value, onchange, disabled = false }: Props = $props();

const CHOICES = $derived(
    ATTENDANCE_STYLES.map((style) => ({
        ...style,
        label: attendanceLabel(style.value),
    })),
);

// No answer yet: every segment takes the colour of actions, as the round
// button of the agenda does, so the group reads as a question.
const answered = $derived(CHOICES.some((c) => c.value === value));

let container: HTMLElement | undefined = $state();

/** Glyph above the label, in all three segments at once. */
let stacked = $state(false);

/** The space between the glyph and the label side by side (`gap-2`). */
const SIDE_GAP = 8;

/** Whether each label fits beside its glyph. A segment is as wide either
 *  way, so stacking never makes the room to unstack. */
function labelsFitBeside(group: HTMLElement): boolean {
    return [...group.querySelectorAll('button')].every((button) => {
        const glyph = button.querySelector('.answer-glyph');
        const label = button.querySelector('.answer-label');
        if (!glyph || !label) return true;
        const style = getComputedStyle(button);
        const room =
            button.clientWidth -
            parseFloat(style.paddingLeft) -
            parseFloat(style.paddingRight);
        return glyph.scrollWidth + SIDE_GAP + label.scrollWidth <= room;
    });
}

$effect(() => {
    const group = container;
    if (!group) return;
    // Measure again when the labels change language.
    void CHOICES;
    const measure = () => {
        stacked = !labelsFitBeside(group);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(group);
    void document.fonts?.ready.then(measure);
    return () => observer.disconnect();
});

const activeIndex = $derived(
    tabStop(
        CHOICES.findIndex((c) => c.value === value),
        CHOICES.length,
    ),
);

function select(next: string) {
    if (disabled) return;
    tapHaptic();
    onchange(next);
}

/** Arrow keys move the selection and the focus with it: a radiogroup is a
 *  single tab stop, not three. Offline, the keys are refused like a tap, which
 *  `offlineGuard` only catches as a click. */
function onkeydown(event: KeyboardEvent) {
    const current = CHOICES.findIndex((c) => c.value === value);
    const index = arrowTarget(event.key, current, CHOICES.length);
    if (index === null) return;
    event.preventDefault();
    if (disabled || writesBlocked()) return;
    select(CHOICES[index].value);
    container?.querySelectorAll('button')[index]?.focus();
}

/** The corners of a segment: the outer ends of the group are round, the
 *  inner corners 16 px. The shape stays the same when a segment is chosen.
 *
 *  The outer ends use half the height, not `rounded-full`: when two corners
 *  on one side add up to more than the height, CSS shrinks every corner of
 *  the box, and the inner ones would turn square. */
function shape(index: number): string {
    if (index === 0) return 'rounded-l-[1.75rem] rounded-r-2xl';
    if (index === CHOICES.length - 1)
        return 'rounded-r-[1.75rem] rounded-l-2xl';
    return 'rounded-2xl';
}
</script>

<div
	bind:this={container}
	role="radiogroup"
	aria-label={m.dashboard_attendanceLabel()}
	class="flex w-full gap-0.5"
>
	{#each CHOICES as choice, index (choice.value)}
		{@const selected = value === choice.value}
		<button
			use:writeGuard
			type="button"
			role="radio"
			aria-checked={selected}
			tabindex={index === activeIndex ? 0 : -1}
			{disabled}
			{onkeydown}
			class="relative flex h-14 min-w-0 flex-1 cursor-pointer items-center justify-center border-2 {stacked ? 'flex-col gap-0.5' : 'gap-2'} px-2 text-sm font-semibold transition-[background-color,color,border-color] duration-200 row-press {shape(index)} {selected ? choice.chip : answered ? 'border-transparent bg-surface-100-900 text-surface-700-300 hover:bg-surface-200-800' : 'border-transparent preset-tonal-primary hover:bg-primary-500/30'} {disabled ? 'opacity-50' : ''}"
			onclick={() => select(choice.value)}
		>
			<span class="answer-glyph text-lg leading-none"><AnswerGlyph status={choice.value} size={20} strokeWidth={2.5} /></span>
			<span class="answer-label max-w-full truncate">{choice.label}</span>
		</button>
	{/each}
</div>
