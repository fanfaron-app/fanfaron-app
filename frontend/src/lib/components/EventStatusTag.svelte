<script lang="ts">
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** Its status, or `DRAFT` or `DELETED`. */
    status: string;
    /** Smaller, for a narrow column such as the matrix's. */
    small?: boolean;
}

const { status, small = false }: Props = $props();
</script>

<!--
	An event's status as a tag after its name, in the lists. A confirmed event
	is the usual case and gets no tag: only the other states show. Night blue,
	the colour of event statuses, apart from the attendance colours.
-->
{#if status === 'PENDING'}
	<span class={['event-tag bg-secondary-100-900 text-secondary-800-200', small && 'small']}>{m.events_toConfirm()}</span>
{:else if status === 'CANCELLED'}
	<span class={['event-tag bg-surface-100-900 text-surface-700-300', small && 'small']}>{m.events_cancelled()}</span>
{:else if status === 'DRAFT'}
	<span class={['event-tag outlined dashed text-surface-700-300', small && 'small']}>{m.events_draft()}</span>
{:else if status === 'DELETED'}
	<span class={['event-tag outlined text-surface-700-300', small && 'small']}>{m.events_deleted()}</span>
{/if}

<style>
	.event-tag {
		display: inline-block;
		vertical-align: 1px;
		border-radius: 9999px;
		padding-inline: 0.5rem;
		font-size: var(--text-xs);
		line-height: 1.125rem;
		font-weight: var(--font-weight-semibold);
		white-space: nowrap;
	}
	/* The outline takes its room from the line, so the tag keeps its height. */
	.event-tag.outlined {
		border: 1px solid currentColor;
		line-height: calc(1.125rem - 2px);
	}
	.event-tag.dashed {
		border-style: dashed;
	}
	.event-tag.small {
		padding-inline: 0.375rem;
		font-size: 0.625rem;
		line-height: 1rem;
	}
</style>
