<script lang="ts">
import { ChevronRight, FlaskConical, Plus, Users } from '@lucide/svelte';
import { onMount } from 'svelte';
import { accountIdentifier } from '#lib/account.ts';
import InvitationCard from '#lib/components/InvitationCard.svelte';
import { CONTACT_EMAIL, contactMailto } from '#lib/contact.ts';
import { demoBand, demoHref, tryOpenDemo } from '#lib/demo.ts';
import { homeHref } from '#lib/nav.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import { hasNoBand } from '#lib/onboarding.ts';
import * as m from '#lib/paraglide/messages.js';
import { auth, currentUser, userFanfares } from '#lib/stores/auth.ts';
import { goto } from '$app/navigation';

let opening = $state(false);
let error = $state('');

const demo = $derived(demoBand($userFanfares));
// The invitations replace the card that tells how to get invited.
const pending = $derived($userFanfares.filter((f) => f.is_pending));
// Once an invitation is accepted here, go to the band's feed.
$effect(() => {
    if (!hasNoBand($userFanfares)) {
        goto(homeHref($userFanfares.filter((f) => !f.is_pending)), {
            replace: true,
        });
    }
});
const canCreate = $derived(!!$currentUser?.can_create_bands);
const identifier = $derived(
    $currentUser ? accountIdentifier($currentUser) : '',
);
const creationMailto = $derived(
    contactMailto(
        m.dashboard_creationMailSubject(),
        // The raw value, as the backoffice search expects it: a phone number
        // keeps its country code.
        m.dashboard_creationMailBody({
            identifier: $currentUser?.email || $currentUser?.phone || '',
        }),
    ),
);

// The cached profile can be a day old. Someone who asked for the right to
// create a band sees it as soon as they come back, not the next day.
onMount(() => {
    if (!$currentUser?.can_create_bands) auth.check(true);
});

/** Open the demo band, building it. */
async function exploreDemo() {
    if (blockedOffline()) return;
    error = '';
    opening = true;
    error = await tryOpenDemo();
    opening = false;
}

// A row on a phone, a column once the three cards sit side by side.
const cardClass =
    'card preset-outlined-surface-200-800 p-4 large:p-6 w-full flex large:flex-col items-center large:items-start gap-4 text-left';
const pressClass =
    'hover:bg-surface-100-900 active:bg-surface-200-800 transition-colors';
const iconClass =
    'size-10 large:size-12 rounded-full flex items-center justify-center shrink-0';
const textClass = 'flex-1 min-w-0 space-y-0.5 large:space-y-1';
// Three cards of one size side by side from 1200, invitations included.
const gridClass = 'grid gap-3 large:gap-6 large:grid-cols-3';
// Under several invitations, the two other cards start a row of their own.
const createClass = $derived(
    pending.length > 1 ? `${cardClass} large:col-start-1` : cardClass,
);
</script>

<svelte:head>
	<title>{m.start_title()}</title>
</svelte:head>

{#snippet chevron()}
	<ChevronRight size={18} aria-hidden="true" class="shrink-0 text-surface-400 large:hidden" />
{/snippet}

{#snippet demoCard(title: string)}
	<span class="{iconClass} bg-secondary-100-900 text-secondary-800-200">
		<FlaskConical size={22} aria-hidden="true" />
	</span>
	<span class={textClass}>
		<span id="start-demo" class="block font-semibold">{title}</span>
		<span id="start-demo-text" class="block text-sm text-surface-600-400">{m.start_demoText()}</span>
	</span>
	{@render chevron()}
{/snippet}

<!-- The home of an account with no band yet, on the first sign-in and after.
     Three ways to start, of equal weight: no icon is filled. The cards that
     lead somewhere are named by their title only, so the description is read
     after it. Side by side from 1200: narrower, the demo's text would not fit.
     An invitation replaces the first card and is answered here. Several
     invitations get their own rows under a heading, above the two other
     cards. -->
<main class="onboarding-screen large:max-w-5xl justify-start p-4 medium:p-8 space-y-6">
	<header class="space-y-1 text-center">
		<h1 class="text-2xl font-bold">{m.start_heading({ name: $currentUser?.name ?? '' })}</h1>
		<p class="text-surface-600-400">{m.start_question()}</p>
	</header>

	{#if error}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
	{/if}

	<!-- One grid in every case: a card answered or declined stays where it is
	     and keeps the instrument picked on the others. -->
	<div class={gridClass}>
		{#if pending.length > 1}
			<h2 class="col-span-full text-sm font-semibold text-warning-600-400">
				{m.dashboard_pendingInvitations({ count: pending.length })}
			</h2>
		{/if}
		{#each pending as fanfare (fanfare.id)}
			<InvitationCard {fanfare} headingLevel={pending.length > 1 ? 3 : 2} />
		{/each}

		{#if pending.length === 0}
			<!-- First: most accounts without a band wait for an invitation, and the
			     account they signed in with is what the board needs. -->
			<section aria-labelledby="start-join" class={cardClass}>
				<span class="{iconClass} bg-surface-100-900 text-surface-600-400">
					<Users size={22} aria-hidden="true" />
				</span>
				<div class={textClass}>
					<h2 id="start-join" class="text-base font-semibold">{m.start_joinTitle()}</h2>
					<p class="text-sm text-surface-600-400">{m.start_joinText()}</p>
					{#if identifier}
						<strong class="mt-2 block rounded-md bg-surface-100-900 px-3 py-2 text-sm wrap-anywhere text-surface-950-50">{identifier}</strong>
					{/if}
				</div>
			</section>
		{/if}

		{#if canCreate}
			<a
				href="/fanfares/new"
				aria-labelledby="start-create"
				aria-describedby="start-create-text"
				class="{createClass} {pressClass}"
			>
				<span class="{iconClass} bg-primary-100-900 text-primary-800-200">
					<Plus size={22} aria-hidden="true" />
				</span>
				<span class={textClass}>
					<span id="start-create" class="block font-semibold">{m.start_createTitle()}</span>
					<span id="start-create-text" class="block text-sm text-surface-600-400">{m.start_createText()}</span>
				</span>
				{@render chevron()}
			</a>
		{:else}
			<!-- Creation is closed: the same card, which says whom to ask. -->
			<div class={createClass}>
				<span class="{iconClass} bg-surface-100-900 text-surface-600-400">
					<Plus size={22} aria-hidden="true" />
				</span>
				<span class={textClass}>
					<span class="block font-semibold">{m.start_createTitle()}</span>
					<span class="block text-sm text-surface-600-400">
						{m.dashboard_creationClosed()}
						<a href={creationMailto} class="anchor wrap-anywhere">{CONTACT_EMAIL}</a>
					</span>
				</span>
			</div>
		{/if}

		{#if demo}
			<a
				href={demoHref(demo.slug)}
				aria-labelledby="start-demo"
				aria-describedby="start-demo-text"
				class="{cardClass} {pressClass}"
			>
				{@render demoCard(m.demo_continue())}
			</a>
		{:else}
			<button
				type="button"
				onclick={exploreDemo}
				disabled={opening}
				aria-labelledby="start-demo"
				aria-describedby="start-demo-text"
				class="{cardClass} {pressClass}"
			>
				{@render demoCard(opening ? m.demo_opening() : m.demo_open())}
			</button>
		{/if}
	</div>
</main>
