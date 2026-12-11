<script lang="ts">
import type { Snippet } from 'svelte';

interface Props {
    /** How many rows to show. */
    count: number;
    /** One row: the markup of a real row, with TextBar for its text. */
    row: Snippet;
    /** Classes of the list, such as the space between rows. */
    class?: string;
    /** Classes of each row. */
    rowClass?: string;
}

const { count, row, class: klass = '', rowClass = '' }: Props = $props();
</script>

<!-- A list skeleton with rows shaped like the real ones. It shows only after
     a short wait, pulses unless motion is reduced, and screen readers skip
     it. -->
<ul class="{klass} skeleton-delayed" aria-hidden="true">
	{#each { length: count } as _}
		<li class="{rowClass} animate-pulse motion-reduce:animate-none">{@render row()}</li>
	{/each}
</ul>
