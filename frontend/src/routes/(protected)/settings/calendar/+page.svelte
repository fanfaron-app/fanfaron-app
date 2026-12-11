<script lang="ts">
import { ChevronRight, RotateCcwKey } from '@lucide/svelte';
import { apiFetch } from '#lib/api.ts';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import CalendarSubscribe from '#lib/components/CalendarSubscribe.svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { auth, currentUser, userFanfares } from '#lib/stores/auth.ts';
import { toaster } from '#lib/toast.ts';

let confirming = $state(false);
let resetting = $state(false);

/** The account's feeds. A profile cached before the API sent the confirmed
 *  one has only the first. */
const feeds = $derived.by(() => {
    const user = $currentUser;
    if (!user) return [];
    const all = [{ label: m.profile_myEvents(), url: user.calendar_url }];
    if (user.calendar_confirmed_url) {
        all.push({
            label: m.calendar_confirmedOnly(),
            url: user.calendar_confirmed_url,
        });
    }
    return all;
});

// Each band has feeds of its own, with every event and not only the ones
// answered present to: the page leads to them, in the order of the settings
// menu.
const bands = $derived($userFanfares.filter((f) => !f.is_pending));

/** Mint new feed tokens, then re-read the profile that carries the URLs. The
 *  addresses are not shown, so a toast says it worked, once the new ones are
 *  in place. */
async function resetLinks() {
    if (resetting || blockedOffline()) return;
    resetting = true;
    try {
        const response = await apiFetch('/api/calendar/user/regenerate', {
            method: 'POST',
        });
        if (!response.ok) {
            toaster.error({ description: m.calendar_resetLinksFailed() });
            return;
        }
        await auth.check(true);
        toaster.success({ description: m.calendar_resetLinksDone() });
    } catch {
        toaster.error({ description: m.calendar_resetLinksFailed() });
    } finally {
        resetting = false;
    }
}
</script>

<!-- Resetting is rare and ends every subscription: an action of the page,
     behind a confirmation, rather than a button among the addresses. -->
<PageHeader
	title={m.profile_calendarFeeds()}
	backHref="/settings"
	actions={[
		{
			icon: RotateCcwKey,
			label: m.calendar_resetLinks(),
			onclick: () => (confirming = true),
			opensDialog: true,
			allowedWhenReadOnly: true,
		},
	]}
/>

{#if $currentUser}
	<section class="space-y-6">
		<p class="text-sm text-surface-500">{m.profile_calendarHint()}</p>

		<CalendarSubscribe {feeds} />

		{#if bands.length > 0}
			<section class="space-y-3">
				<div>
					<h2 class="text-sm font-semibold">{m.calendar_bandFeeds()}</h2>
					<p class="text-sm text-surface-500">{m.calendar_bandFeedsHint()}</p>
				</div>
				<nav aria-label={m.calendar_bandFeeds()} class="card preset-outlined-surface-500 overflow-hidden divide-y divide-surface-200-800">
					{#each bands as band (band.slug)}
						<a
							href="/fanfare/{band.slug}/settings/calendar"
							class="flex items-center gap-3 min-h-14 px-4 py-2 hover:bg-surface-100-900 active:bg-surface-200-800 transition-colors"
						>
							<BandAvatar logo={band.logo} name={band.name} size={28} />
							<span class="flex-1 min-w-0 truncate">{band.name}</span>
							<ChevronRight size={16} class="shrink-0 text-surface-400" />
						</a>
					{/each}
				</nav>
			</section>
		{/if}
	</section>

	<ConfirmDialog
		bind:open={confirming}
		title={m.calendar_resetLinksTitle()}
		description={m.calendar_resetLinksBody()}
		confirmLabel={m.calendar_resetLinks()}
		onConfirm={resetLinks}
	/>
{/if}
