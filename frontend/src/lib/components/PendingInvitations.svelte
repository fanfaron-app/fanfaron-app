<script lang="ts">
import BandAvatar from '#lib/components/BandAvatar.svelte';
import * as m from '#lib/paraglide/messages.js';
import { userFanfares } from '#lib/stores/auth.ts';
import { page } from '$app/state';

// The bands that invited this account and wait for an answer, into the band
// or onto its board. An invitation belongs to the person, not to a band, so
// every feed shows it.
const pending = $derived(
    $userFanfares.filter((f) => f.is_pending || !!f.board_invitation),
);

/** The invitation opened in the detail pane, by its band's slug. */
const opened = $derived(
    page.params.targetType === 'invitation' ? page.params.targetId : null,
);
</script>

<!-- Pinned above everything else in the feed. A row only leads to the
     invitation, where the answer is given: the feed asks for nothing. -->
{#if pending.length > 0}
	<section aria-label={m.dashboard_pendingInvitations({ count: pending.length })} class="mb-0.5 space-y-0.5">
		{#each pending as fanfare (fanfare.id)}
			{@const title = fanfare.is_pending
				? m.activity_invitedBy({ band: fanfare.name })
				: m.activity_boardInvitedBy({ band: fanfare.name })}
			<div class="relative flex items-center gap-3 rounded-lg border-2 px-3 py-2.5 {opened === fanfare.slug ? 'border-warning-500/60 bg-warning-500/30' : 'border-warning-500/40 bg-warning-500/20 hover:bg-warning-500/30'}">
				<a href="/fanfare/{page.params.slug}/activity/invitation/{fanfare.slug}" class="absolute inset-0 rounded-lg row-press" aria-label={title} aria-current={opened === fanfare.slug ? 'page' : undefined}></a>
				<BandAvatar logo={fanfare.logo} name={fanfare.name} size={40} class="shrink-0" />
				<div class="min-w-0 flex-1">
					<p class="text-sm font-semibold wrap-anywhere">{title}</p>
					<p class="text-xs text-warning-800-200 mt-0.5">{m.activity_invitationHint()}</p>
				</div>
			</div>
		{/each}
	</section>
{/if}
