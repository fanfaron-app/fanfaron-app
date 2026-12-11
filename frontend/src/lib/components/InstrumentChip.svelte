<script lang="ts">
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import { instrumentKindLabel } from '#lib/instruments.ts';

interface Props {
    kind: string;
    pressed: boolean;
    disabled?: boolean;
    onclick: () => void;
}

const { kind, pressed, disabled = false, onclick }: Props = $props();
</script>

<button
	type="button"
	aria-pressed={pressed}
	{disabled}
	{onclick}
	class="btn btn-sm rounded-full {pressed ? 'preset-filled-primary-500' : 'preset-tonal'}"
>
	<InstrumentIcon {kind} size={16} />
	{instrumentKindLabel(kind)}
</button>
