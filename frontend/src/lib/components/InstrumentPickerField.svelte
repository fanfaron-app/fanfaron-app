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
    /** No row for no instrument: one must be chosen. The field then reads
     *  "Choose" until it is. */
    required?: boolean;
    onpick: (id: string) => void;
    disabled?: boolean;
    /** The id of what describes the field, such as a hint under it. */
    describedby?: string;
}

let {
    label,
    instruments,
    value,
    noneLabel = m.common_noInstrument(),
    required = false,
    onpick,
    disabled = false,
    describedby,
}: Props = $props();

/** The row for no instrument. Its id is the empty value. */
const NONE: Instrument = { id: '', kind: '' };

const groups = $derived(
    required
        ? [{ items: instruments }]
        : [{ items: [NONE] }, { items: instruments }],
);

/** What a row reads as. */
function rowLabel(instrument: Instrument): string {
    return instrument.id ? instrumentKindLabel(instrument.kind) : noneLabel;
}
</script>

<!-- A required choice is read at a glance, as on the page of an event: no
     search, however many instruments the band has. -->
<PickerField
	{label}
	title={label}
	{groups}
	{value}
	{onpick}
	{disabled}
	{describedby}
	placeholder={required ? m.dashboard_instrumentChoose() : ''}
	noSearch={required}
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
