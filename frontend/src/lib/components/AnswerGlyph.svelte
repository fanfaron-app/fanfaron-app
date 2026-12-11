<script lang="ts">
import { ATTENDANCE_STYLES } from '#lib/attendance.ts';

interface Props {
    /** The answer, or null when there is none: no glyph then. */
    status: string | null;
    size?: number;
    strokeWidth?: number;
}

const { status, size = 14, strokeWidth = 2 }: Props = $props();

const style = $derived(ATTENDANCE_STYLES.find((s) => s.value === status));
</script>

<!-- The glyph of an answer, the same wherever an answer shows. Decorative: a
     label always says the answer. -->
{#if style?.icon}
	<style.icon {size} {strokeWidth} aria-hidden="true" />
{:else if style?.symbol}
	<span class="font-bold leading-none" aria-hidden="true">{style.symbol}</span>
{/if}
