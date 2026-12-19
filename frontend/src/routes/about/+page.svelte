<script lang="ts">
import { Capacitor } from '@capacitor/core';
import {
    BadgeEuro,
    Bug,
    ChevronRight,
    FileText,
    Landmark,
    Receipt,
    Scale,
    Shield,
} from '@lucide/svelte';
import PublicFooter from '#lib/components/PublicFooter.svelte';
import PublicPageHeader from '#lib/components/PublicPageHeader.svelte';
import * as m from '#lib/paraglide/messages.js';

const version = __APP_VERSION__;

const links = [
    {
        href: 'https://github.com/fanfaron-app/fanfaron-app/issues',
        label: () => m.about_bugTracker(),
        icon: Bug,
        external: true,
    },
    {
        href: '/privacy',
        label: () => m.about_privacyPolicy(),
        icon: Shield,
        external: false,
    },
    {
        href: '/terms',
        label: () => m.about_termsOfService(),
        icon: FileText,
        external: false,
    },
    // The native apps say nothing of payment.
    ...(Capacitor.isNativePlatform()
        ? []
        : [
              {
                  href: '/pricing',
                  label: () => m.pricing_link(),
                  icon: BadgeEuro,
                  external: false,
              },
              {
                  href: '/sales-terms',
                  label: () => m.about_salesTerms(),
                  icon: Receipt,
                  external: false,
              },
          ]),
    {
        href: '/legal',
        label: () => m.legal_link(),
        icon: Landmark,
        external: false,
    },
    {
        href: 'https://opensource.org/licenses/MIT',
        label: () => m.about_license(),
        icon: Scale,
        external: true,
        detail: 'MIT',
    },
];
</script>

<svelte:head>
	<title>{m.about_title()}</title>
</svelte:head>

<div class="min-h-dvh bg-surface-50-950">
	<PublicPageHeader title={m.about_heading()} />

	<main class="container mx-auto max-w-3xl p-4 pb-12">
		<div class="flex flex-col items-center py-8 space-y-3">
			<!-- The app's own icon, not a stand-in glyph. Decorative alt: the
			     heading right below already names it. -->
			<img src="/icon.svg" alt="" width="80" height="80" class="w-20 h-20" />
			<h2 class="text-2xl font-bold">Fanfaron.app</h2>
			<p class="text-sm text-surface-600-400">{m.about_version({ version })}</p>
			<p class="text-sm text-surface-600-400 text-center max-w-sm">{m.about_description()}</p>
		</div>

		<div class="card preset-filled-surface-100-900 overflow-hidden">
			{#each links as link, i}
				<a
					href={link.href}
					target={link.external ? '_blank' : undefined}
					rel={link.external ? 'noopener noreferrer' : undefined}
					class="flex items-center gap-3 px-4 py-3.5 hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors {i > 0 ? 'border-t border-surface-200-800' : ''}"
				>
					<link.icon size={20} class="text-surface-500 shrink-0" />
					<span class="flex-1 text-sm font-medium">{link.label()}</span>
					{#if link.detail}
						<span class="text-xs text-surface-600-400">{link.detail}</span>
					{/if}
					<ChevronRight size={16} class="text-surface-400 shrink-0" />
				</a>
			{/each}
		</div>

		<p class="text-center text-sm text-surface-600-400 mt-8 [&_a]:text-primary-800-200 [&_a]:underline [&_a]:font-medium">
			{@html m.about_feedback()}
		</p>

		<p class="text-center text-xs text-surface-600-400 mt-3">
			{m.about_madeBy({ author: 'Éloi Rivard' })}
		</p>
	</main>
</div>

<!-- The list above links to the Legal notice and the pricing. -->
<PublicFooter about={false} legal={false} pricing={false} />
