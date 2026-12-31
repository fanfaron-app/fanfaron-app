<script lang="ts">
import type { HTMLAttributes } from 'svelte/elements';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';

interface Props extends HTMLAttributes<HTMLSpanElement> {
    kind: string | null;
    /** Diameter of the disc, in pixels. */
    size?: 24 | 28 | 36;
}

const { kind, size = 28, ...rest }: Props = $props();

const ICON: Record<number, number> = { 24: 15, 28: 18, 36: 20 };
const DISC: Record<number, string> = {
    24: 'size-6',
    28: 'size-7',
    36: 'size-9',
};
</script>

<!-- A section's instrument in a disc. The same disc in the
     musician list and the instrument settings, so a section looks the same
     everywhere. Decorative: a label always names the instrument nearby. -->
<span
	{...rest}
	class="flex shrink-0 items-center justify-center rounded-full {DISC[size]} preset-tonal-surface"
	aria-hidden="true"
>
	<InstrumentIcon {kind} size={ICON[size]} />
</span>
