<script lang="ts">
import { Capacitor } from '@capacitor/core';
import PublicFooter from '#lib/components/PublicFooter.svelte';
import PublicPageHeader from '#lib/components/PublicPageHeader.svelte';
import * as m from '#lib/paraglide/messages.js';

// The native apps say nothing of payment, not even who handles it: the app
// stores forbid it.
const withBilling = (body: () => string, billing: () => string) => () =>
    Capacitor.isNativePlatform() ? body() : `${body()}\n${billing()}`;

const sections = [
    { title: m.privacy_controller_title, body: m.privacy_controller_body },
    {
        title: m.privacy_data_title,
        body: withBilling(m.privacy_data_body, m.privacy_data_billing),
        list: true,
    },
    {
        title: m.privacy_sharing_title,
        body: withBilling(m.privacy_sharing_body, m.privacy_sharing_billing),
        list: true,
    },
    { title: m.privacy_notrack_title, body: m.privacy_notrack_body },
    {
        title: m.privacy_retention_title,
        body: withBilling(
            m.privacy_retention_body,
            m.privacy_retention_billing,
        ),
        list: true,
    },
    { title: m.privacy_storage_title, body: m.privacy_storage_body },
    { title: m.privacy_rights_title, body: m.privacy_rights_body },
    { title: m.privacy_changes_title, body: m.privacy_changes_body },
];
</script>

<svelte:head>
	<title>{m.privacy_title()}</title>
</svelte:head>

<div class="min-h-dvh bg-surface-50-950">
	<PublicPageHeader title={m.privacy_heading()} />

	<main class="container mx-auto max-w-3xl p-4 pb-12 space-y-6">
		<p class="text-sm text-surface-600-400 leading-relaxed">{m.privacy_intro()}</p>

		{#each sections as section (section.title)}
			<section class="space-y-2">
				<h2 class="text-base font-semibold">{section.title()}</h2>
				{#if section.list}
					<ul class="list-disc pl-5 space-y-1 text-sm text-surface-600-400 leading-relaxed">
						{#each section.body().split('\n') as item}
							<li>{item}</li>
						{/each}
					</ul>
				{:else}
					{#each section.body().split('\n\n') as para}
						<p class="text-sm text-surface-600-400 leading-relaxed [&_a]:underline [&_a]:font-medium">{@html para}</p>
					{/each}
				{/if}
			</section>
		{/each}

		<p class="text-xs text-surface-400 pt-4">{m.privacy_updated()}</p>
	</main>
</div>

<PublicFooter />
