<script lang="ts">
import { overlaysSettled } from '#lib/close-on-back.svelte.ts';
import BoardInvitationCard from '#lib/components/BoardInvitationCard.svelte';
import InvitationCard from '#lib/components/InvitationCard.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import * as m from '#lib/paraglide/messages.js';
import { currentUser, userFanfares } from '#lib/stores/auth.ts';
import { goto } from '$app/navigation';

interface Props {
    /** The slug of the band that sent the invitation. */
    slug: string;
    /** The feed the invitation was opened from. */
    back: string;
}

const { slug, back }: Props = $props();

// An invitation into the band, or onto the board of a band the account is in.
const fanfare = $derived(
    $userFanfares.find(
        (f) => f.slug === slug && (f.is_pending || !!f.board_invitation),
    ),
);

// Joined or declined: the invitation is gone, so the pane goes back to the
// feed, in place of this entry. The decline dialog may still hold an entry of
// its own: going back over it first keeps Back from returning here. Signing
// out also empties the bands, but then sign-out leads the way.
let leaving = false;
$effect(() => {
    if (fanfare || leaving || !$currentUser) return;
    leaving = true;
    overlaysSettled().then(() => goto(back, { replace: true }));
});
</script>

<PageHeader title={m.activity_invitationHeading()} backHref={back} />
<!-- One card per band: opening another invitation starts afresh, without the
     answer or the error of the previous one. -->
{#if fanfare?.is_pending}
	{#key fanfare.id}
		<InvitationCard {fanfare} headingLevel={2} />
	{/key}
{:else if fanfare?.board_invitation}
	{#key fanfare.id}
		<BoardInvitationCard {fanfare} invitation={fanfare.board_invitation} />
	{/key}
{/if}
