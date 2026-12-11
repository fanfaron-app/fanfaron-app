<script lang="ts">
import InvitationCard from '#lib/components/InvitationCard.svelte';
import * as m from '#lib/paraglide/messages.js';
import { userFanfares } from '#lib/stores/auth.ts';

interface Props {
    /** Spacing around the dashboard. It goes away with the dashboard when
     *  there is nothing to show. */
    class?: string;
}

let { class: className = '' }: Props = $props();

// An account with no band but invitations: the home shows them in full, to
// answer. Without either, the home is /start.
const pendingFanfares = $derived($userFanfares.filter((f) => f.is_pending));
</script>

{#if pendingFanfares.length > 0}
<div class="space-y-4 {className}">
	<h2 class="text-sm font-semibold text-warning-600-400">
		{m.dashboard_pendingInvitations({ count: pendingFanfares.length })}
	</h2>
	{#each pendingFanfares as fanfare (fanfare.id)}
		<InvitationCard {fanfare} />
	{/each}
</div>
{/if}
