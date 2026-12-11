<script lang="ts">
import { Capacitor } from '@capacitor/core';
import { BadgeEuro, Info, Landmark } from '@lucide/svelte';
import { reserveFooter } from '#lib/actions/reserveFooter.ts';
import LanguageSwitch from '#lib/components/LanguageSwitch.svelte';
import * as m from '#lib/paraglide/messages.js';
import { coarsePointer } from '#lib/stores/device.ts';

interface Props {
    /** Whether to link to the About page. The About page itself does not. */
    about?: boolean;
    /** Whether to link to the Legal notice. The Legal notice itself does not. */
    legal?: boolean;
    /** Whether to link to the pricing. The pricing page itself does not. */
    pricing?: boolean;
}

let { about = true, legal = true, pricing = true }: Props = $props();

// The native apps say nothing of payment.
const web = !Capacitor.isNativePlatform();
</script>

<!-- The footer of the pages seen without an account. The display settings,
     where the language is otherwise picked, need an account. The native app
     follows the phone's language, so only a browser offers the choice here.
     The pricing is on the website only: the native apps say nothing of
     payment.
     The About page links to the Terms, the Terms of sale, the Privacy
     policy, the license and the source. The Legal notice has its own link: the law wants it easy to
     reach. -->
<footer use:reserveFooter class="flex flex-wrap items-center justify-center gap-x-6 gap-y-1 px-4 pt-2 pb-[calc(1rem+var(--sai-bottom-max))]">
	{#if web}
		<LanguageSwitch />
	{/if}
	{#if pricing && web}
		<a href="/pricing" class="btn btn-sm gap-1.5 text-surface-700-300 hover:preset-tonal {$coarsePointer ? 'h-11' : ''}">
			<BadgeEuro size={16} aria-hidden="true" />
			{m.pricing_link()}
		</a>
	{/if}
	{#if about}
		<a href="/about" class="btn btn-sm gap-1.5 text-surface-700-300 hover:preset-tonal {$coarsePointer ? 'h-11' : ''}">
			<Info size={16} aria-hidden="true" />
			{m.about_link()}
		</a>
	{/if}
	{#if legal}
		<a href="/legal" class="btn btn-sm gap-1.5 text-surface-700-300 hover:preset-tonal {$coarsePointer ? 'h-11' : ''}">
			<Landmark size={16} aria-hidden="true" />
			{m.legal_link()}
		</a>
	{/if}
</footer>
