<script lang="ts">
import InstrumentRow from '#lib/components/InstrumentRow.svelte';
import PickerField from '#lib/components/PickerField.svelte';
import { instrumentKindLabel } from '#lib/instruments.ts';
import * as m from '#lib/paraglide/messages.js';

/** An instrument of the band. */
interface Instrument {
    id: string;
    kind: string;
}

interface Props {
    label: string;
    instruments: Instrument[];
    /** The chosen instrument's id, or '' for none. */
    value: string;
    /** The first row, for no instrument. */
    noneLabel?: string;
    onpick: (id: string) => void;
    disabled?: boolean;
}

let {
    label,
    instruments,
    value,
    noneLabel = m.common_noInstrument(),
    onpick,
    disabled = false,
}: Props = $props();

/** The row for no instrument. Its id is the empty value. */
const NONE: Instrument = { id: '', kind: '' };

const groups = $derived([{ items: [NONE] }, { items: instruments }]);

/** What a row reads as. */
function rowLabel(instrument: Instrument): string {
    return instrument.id ? instrumentKindLabel(instrument.kind) : noneLabel;
}
</script>

<PickerField
	{label}
	title={label}
	{groups}
	{value}
	{onpick}
	{disabled}
	itemId={(instrument) => instrument.id}
	itemLabel={rowLabel}
>
	{#snippet item(instrument)}
		{#if instrument.id}
			<InstrumentRow kind={instrument.kind} />
		{:else}
			<span class="text-sm">{noneLabel}</span>
		{/if}
	{/snippet}
</PickerField>
