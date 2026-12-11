<script lang="ts">
import { Plus } from '@lucide/svelte';
import { writeGuard } from '#lib/offline/guard.ts';

interface Props {
    label: string;
    /** The creation page of a band. */
    href?: string;
    /** In the all-bands view: ask which band first. */
    onclick?: (event: MouseEvent) => void;
}

const { label, href, onclick }: Props = $props();
</script>

<!-- The create button of an empty detail pane. It does what the header's
     create button does, with a text label. It is blocked offline like any
     other write. -->
{#if onclick}
	<button use:writeGuard type="button" aria-haspopup="dialog" data-pane-create class="btn preset-filled-primary-500 gap-2" {onclick}>
		<Plus />{label}
	</button>
{:else}
	<a use:writeGuard {href} data-pane-create class="btn preset-filled-primary-500 gap-2">
		<Plus />{label}
	</a>
{/if}
