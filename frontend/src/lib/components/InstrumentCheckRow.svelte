<script lang="ts">
import InstrumentRow from '#lib/components/InstrumentRow.svelte';

interface Props {
    kind: string;
    checked: boolean;
    /** The reader's own instrument, starred. */
    mine?: boolean;
    disabled?: boolean;
    /** Download progress of this instrument, from 0 to 1, or null. */
    progress?: number | null;
    /** Locked while a download runs: it cannot change, but it is not out of
     *  use, so it keeps full strength. */
    busy?: boolean;
    onchange: (checked: boolean) => void;
}

const {
    kind,
    checked,
    mine = false,
    disabled = false,
    progress = null,
    busy = false,
    onchange,
}: Props = $props();

// Every row a download locks stays at full strength, whether its own part of
// the download is done or not: only its checkbox shows it cannot change.
const dimmed = $derived(disabled && !busy);
</script>

<!-- One instrument in a list where several can be picked: the row of the
     instrument sheet, with a checkbox at the end. The whole row can be tapped,
     and a picked row is tinted so it stands out while scrolling. No colour
     transition: the offline page fills its picks after loading, and the tint
     would fade in. A disabled row is dimmed to 38%, per MD3, unless a running
     download locks it. -->
<label
	class="flex min-h-14 items-center gap-3 rounded-xl px-3 {checked ? 'bg-primary-500/10' : ''} {dimmed ? 'cursor-not-allowed opacity-38' : disabled ? 'cursor-default' : `cursor-pointer ${checked ? '' : 'hover:bg-surface-100-900'}`}"
>
	<span class="min-w-0 flex-1"><InstrumentRow {kind} {mine} {progress} /></span>
	<input
		type="checkbox"
		class="checkbox"
		{checked}
		{disabled}
		onchange={(e) => onchange(e.currentTarget.checked)}
	/>
</label>
