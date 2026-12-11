<script lang="ts">
import { Capacitor } from '@capacitor/core';
import { Lock } from '@lucide/svelte';
import { subscriptionHref } from '#lib/billing.ts';
import * as m from '#lib/paraglide/messages.js';
import { page } from '$app/state';

interface Props {
    /** The band's name. */
    band: string;
    /** The band's slug, for the link to its subscription. */
    slug: string;
    /** Whether the reader sits on its board. */
    isBoard: boolean;
}

const { band, slug, isBoard }: Props = $props();

// The app stores do not let an app lead its users to pay elsewhere: the
// Android app names the website without a link, the iOS app says nothing of
// it. Only the website tells the board how to reopen the band.
const platform = Capacitor.getPlatform();

// On the subscription page, the button would lead to the page shown.
const onSubscriptionPage = $derived(
    page.url.pathname.startsWith(subscriptionHref(slug)),
);
</script>

<!-- A band whose free months and cover ran out: everyone still reads it,
     nobody changes it. The icon sits on the first line of the text; the
     board's button lines up with the text, under it on a narrow window and
     beside it on a wider one. -->
<section aria-label={m.readOnly_bannerLabel()} class="flex flex-col gap-2 px-4 py-3 text-sm bg-surface-100-900 border-b border-surface-200-800 medium:flex-row medium:items-center medium:gap-4">
	<div class="flex flex-1 min-w-0 items-start gap-3">
		<Lock size={20} aria-hidden="true" class="shrink-0 text-surface-700-300" />
		<p class="text-surface-700-300">
			<strong class="font-semibold text-surface-950-50">{m.readOnly_bannerTitle({ band })}</strong>
			<!-- The musicians learn why, and who can change it: on iOS, where the
			     app says nothing of payment, only who to ask. -->
			{#if !isBoard && platform === 'ios'}
				{m.readOnly_bannerMemberIos()}
			{:else if !isBoard}
				{m.readOnly_bannerMember()}
			{:else if platform === 'android'}
				{m.readOnly_bannerBoardAndroid()}
			{:else if platform === 'ios'}
				{m.readOnly_bannerBoardIos()}
			{:else}
				{m.readOnly_bannerBoardWeb()}
			{/if}
		</p>
	</div>
	{#if isBoard && platform === 'web' && !onSubscriptionPage}
		<a class="btn preset-filled-primary-500 self-start ml-8 medium:ml-0 medium:self-center shrink-0" href={subscriptionHref(slug)}>{m.subscription_manage()}</a>
	{/if}
</section>
