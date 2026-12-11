<script lang="ts">
import PickerField from '#lib/components/PickerField.svelte';
import { eventTypeOptions } from '#lib/eventTypes.ts';

interface Props {
    label: string;
    /** The first row, for no type. */
    noneLabel: string;
    /** The chosen type, or '' for none. */
    value: string;
    onpick: (type: string) => void;
    invalid?: boolean;
    /** The id of what describes the field, such as its saving state. */
    describedby?: string;
}

let {
    label,
    noneLabel,
    value,
    onpick,
    invalid = false,
    describedby,
}: Props = $props();

const groups = $derived([
    { items: [{ id: '', name: noneLabel }] },
    { items: eventTypeOptions() },
]);
</script>

<PickerField
	{label}
	title={label}
	{groups}
	{value}
	{onpick}
	{invalid}
	{describedby}
	itemId={(type) => type.id}
	itemLabel={(type) => type.name}
/>
