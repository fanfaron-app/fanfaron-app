<script lang="ts">
import { ExternalLink } from '@lucide/svelte';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** Whether the board member accepted the sales terms (and the mandate). */
    accepted: boolean;
    /** Whether a consumer asked for the paid period to start at once. */
    immediateStart: boolean;
    /** The direct debit mandate is accepted with the terms. */
    withMandate?: boolean;
    /** A consumer whose paid period starts within the 14 days of withdrawal
     *  must ask for it (Code de la consommation, L. 221-25). */
    askImmediateStart?: boolean;
}

let {
    accepted = $bindable(),
    immediateStart = $bindable(),
    withMandate = false,
    askImmediateStart = false,
}: Props = $props();
</script>

<!-- Each box is ticked from its whole row, and the terms open from a row of
     their own: a link inside the label is a small target, and a tap beside
     it ticks the box instead. -->
<div class="text-sm">
	<a
		href="/sales-terms"
		target="_blank"
		rel="noopener"
		class="relative -mx-3 flex items-center gap-3 rounded-lg px-3 py-3 min-h-12 row-press hover:bg-surface-100-900 transition-colors text-primary-700-300"
	>
		<span class="flex-1">{m.subscription_readTerms()}</span>
		<ExternalLink size={16} aria-hidden="true" class="shrink-0" />
	</a>
	<label class="relative -mx-3 flex items-start gap-3 rounded-lg px-3 py-3 min-h-12 row-press cursor-pointer">
		<input type="checkbox" class="checkbox mt-0.5" bind:checked={accepted} required />
		<span>{withMandate ? m.subscription_acceptMandate() : m.subscription_acceptTerms()}</span>
	</label>
	{#if askImmediateStart}
		<label class="relative -mx-3 flex items-start gap-3 rounded-lg px-3 py-3 min-h-12 row-press cursor-pointer">
			<input type="checkbox" class="checkbox mt-0.5" bind:checked={immediateStart} required />
			<span>{m.subscription_immediateStart()}</span>
		</label>
	{/if}
</div>
