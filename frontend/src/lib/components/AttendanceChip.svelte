<script lang="ts">
import { Check, X } from '@lucide/svelte';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** The reader's answer. Nothing shows without one. */
    status: string | null;
}

let { status }: Props = $props();

// An absence is told quietly: on a past event, it is not news.
const config = $derived(
    status === 'PRESENT'
        ? { label: m.status_present(), style: 'text-success-700-300' }
        : status === 'MAYBE'
          ? { label: m.status_maybe(), style: 'text-warning-700-300' }
          : status === 'ABSENT'
            ? { label: m.status_absent(), style: 'text-surface-600-400' }
            : null,
);
</script>

<!-- The reader's answer, the same way on every row of the feed: an icon and
     a word, right after the title. -->
{#if config}
	<span class="inline-flex items-center gap-0.5 text-xs font-semibold whitespace-nowrap {config.style}">
		{#if status === 'PRESENT'}
			<Check size={14} strokeWidth={2.5} aria-hidden="true" />
		{:else if status === 'ABSENT'}
			<X size={14} strokeWidth={2.5} aria-hidden="true" />
		{:else}
			<span class="font-bold" aria-hidden="true">?</span>
		{/if}
		{config.label}
	</span>
{/if}
