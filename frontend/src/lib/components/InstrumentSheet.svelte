<script lang="ts">
import InstrumentRow from '#lib/components/InstrumentRow.svelte';
import PickerSheet from '#lib/components/PickerSheet.svelte';
import { instrumentKindLabel } from '#lib/instruments.ts';
import * as m from '#lib/paraglide/messages.js';

interface Instrument {
    id: string;
    kind: string;
}

interface Props {
    open: boolean;
    title: string;
    instruments: Instrument[];
    /** Instruments the band does not play but keeps sheet music for, listed
     *  apart under their own heading. */
    others?: Instrument[];
    /** The instrument chosen now. */
    value: string | null;
    /** The instrument to point out: the reader's own, or the musician's usual
     *  one when the board sets someone else's. */
    mine?: string | null;
    /** What that instrument is called in the list; "My instrument" by default. */
    mineLabel?: string;
    onpick: (id: string) => void;
    /** Where the sheet is mounted. See PickerSheet. */
    target?: HTMLElement;
    /** The button that opens it. See PickerSheet. */
    anchor?: () => HTMLElement | null;
}

let {
    open = $bindable(),
    title,
    instruments,
    others = [],
    value,
    mine = null,
    mineLabel,
    onpick,
    target,
    anchor,
}: Props = $props();

/** An instrument's name. */
function label(instrument: Instrument): string {
    return instrumentKindLabel(instrument.kind);
}
</script>

<!-- One row per instrument, all of the same height. Long names do not change
     the size of the rows. -->
<PickerSheet
	bind:open
	{title}
	groups={others.length > 0
		? [{ items: instruments }, { label: m.partitions_otherInstruments(), items: others }]
		: [{ items: instruments }]}
	value={value ?? ''}
	itemId={(instrument) => instrument.id}
	itemLabel={label}
	{onpick}
	{target}
	{anchor}
	noSearch
>
	{#snippet item(instrument)}
		<InstrumentRow kind={instrument.kind} mine={instrument.id === mine} {mineLabel} />
	{/snippet}
</PickerSheet>
