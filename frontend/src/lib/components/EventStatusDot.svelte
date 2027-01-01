<script lang="ts">
import { Check, Clock, PenLine, Trash2, X } from '@lucide/svelte';
import Tooltip from '#lib/components/Tooltip.svelte';
import * as m from '#lib/paraglide/messages.js';
import { coarsePointer } from '#lib/stores/device.ts';

interface Props {
    /** Its status, or `DRAFT` or `DELETED`. */
    status: string;
    showLabel?: boolean;
    class?: string;
    /** Corner badge on a 32px band logo, where a full-size dot would swallow it.
     *  Everywhere the dot stands on its own, leave this alone. */
    size?: 'badge' | 'md' | 'row';
    /** Beside a text that already says the status: no label, no tooltip. */
    decorative?: boolean;
}

const {
    status,
    showLabel = false,
    class: className = '',
    size = 'md',
    decorative = false,
}: Props = $props();

// A round glyph inside a round badge leaves a thin ring, and the smaller the dot
// the less the stroke lands on the pixel grid: it spreads unevenly and the ring
// reads as off-centre. Hence X rather than Ban for the cancelled state, one
// stroke weight for the three glyphs so none looks fainter than its neighbours,
// and an icon that follows the dot instead of staying put as it once did.
// `row` fills the 24 px leading slot of a list row, beside 24 px icons: a
// 20 px dot there looks smaller than the icons under it, the pale "to
// confirm" one most of all.
const DOT_SIZES = { badge: 'size-[16px]', md: 'size-[20px]', row: 'size-6' };
const ICON_SIZES = { badge: 10, md: 12, row: 14 };
const dotSize = $derived(DOT_SIZES[size]);
const iconSize = $derived(ICON_SIZES[size]);
const STROKE_WIDTH = 3;

// Deliberately NOT the success/warning/error triad: that traffic-light language
// is reserved for attendance (present/maybe/absent). Nor brass, the primary: it
// marks actions and the selected row, and a brass dot sat next to the orange
// "maybe" of the same row. Event status uses night blue: solid when confirmed,
// tinted when still to confirm. A cancelled event gets a muted neutral. The
// tint is opaque, so a band logo under the corner badge does not show through.
const config = $derived(
    status === 'CONFIRMED'
        ? {
              cls: 'preset-filled-secondary-800-200',
              label: m.events_confirmed(),
          }
        : status === 'CANCELLED'
          ? {
                cls: 'bg-surface-500 text-surface-contrast-500 opacity-60',
                label: m.events_cancelled(),
            }
          : status === 'DELETED'
            ? {
                  cls: 'bg-surface-500 text-surface-contrast-500',
                  label: m.events_deleted(),
              }
            : status === 'DRAFT'
              ? {
                    cls: 'border border-dashed border-surface-600-400 text-surface-700-300',
                    label: m.events_draft(),
                }
              : {
                    cls: 'bg-secondary-100-900 text-secondary-700-300 inset-ring inset-ring-secondary-500/50',
                    label: m.events_toConfirm(),
                },
);
</script>

{#snippet dot(attrs: Record<string, unknown>, lifted: boolean)}
	<span
		{...attrs}
		class={[
			'status-dot inline-flex items-center justify-center rounded-full',
			dotSize,
			config.cls,
			lifted && 'relative z-[1]',
		]}
		aria-label={showLabel || decorative ? undefined : config.label}
		aria-hidden={showLabel || decorative ? true : undefined}
	>
		{#if status === 'CONFIRMED'}
			<Check size={iconSize} strokeWidth={STROKE_WIDTH} aria-hidden="true" />
		{:else if status === 'CANCELLED'}
			<X size={iconSize} strokeWidth={STROKE_WIDTH} aria-hidden="true" />
		{:else if status === 'DRAFT'}
			<PenLine size={iconSize} strokeWidth={2.5} aria-hidden="true" />
		{:else if status === 'DELETED'}
			<Trash2 size={iconSize} strokeWidth={2.5} aria-hidden="true" />
		{:else}
			<Clock size={iconSize} strokeWidth={STROKE_WIDTH} aria-hidden="true" />
		{/if}
	</span>
{/snippet}

<!--
	The dot often sits in a row link whose press layer (`row-press`) covers the
	whole row. To open the tooltip, the dot is lifted above that layer so the
	pointer reaches it. A click still opens the link. The dot is lifted only when
	a tooltip can show: otherwise a press would dim the row but not the dot.
-->
<span class="inline-flex items-center gap-1.5 shrink-0 {className}">
	{#if decorative}
		{@render dot({}, false)}
	{:else if showLabel}
		{@render dot({}, false)}
		<span class="text-xs text-surface-600-400">{config.label}</span>
	{:else}
		<Tooltip label={config.label}>
			{#snippet trigger(attrs)}
				{@render dot(attrs, !$coarsePointer)}
			{/snippet}
		</Tooltip>
	{/if}
</span>
