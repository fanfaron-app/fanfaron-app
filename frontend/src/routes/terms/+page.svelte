<script lang="ts">
import { Capacitor } from '@capacitor/core';
import PublicFooter from '#lib/components/PublicFooter.svelte';
import PublicPageHeader from '#lib/components/PublicPageHeader.svelte';
import * as m from '#lib/paraglide/messages.js';

const sections = [
    { title: m.terms_service_title, body: m.terms_service_body },
    // The native apps say nothing of subscriptions: the app stores forbid it.
    ...(!Capacitor.isNativePlatform()
        ? [{ title: m.terms_bands_title, body: m.terms_bands_body }]
        : []),
    { title: m.terms_use_title, body: m.terms_use_body, list: true },
    { title: m.terms_content_title, body: m.terms_content_body },
    {
        id: 'moderation',
        title: m.terms_moderation_title,
        body: m.terms_moderation_body,
    },
    { title: m.terms_availability_title, body: m.terms_availability_body },
    { title: m.terms_liability_title, body: m.terms_liability_body },
    { title: m.terms_termination_title, body: m.terms_termination_body },
    { title: m.terms_law_title, body: m.terms_law_body },
    { title: m.terms_changes_title, body: m.terms_changes_body },
];
</script>

<svelte:head>
	<title>{m.terms_title()}</title>
</svelte:head>

<div class="min-h-dvh bg-surface-50-950">
	<PublicPageHeader title={m.terms_heading()} />

	<main class="container mx-auto max-w-3xl p-4 pb-12 space-y-6">
		<p class="text-sm text-surface-600-400 leading-relaxed">{m.terms_intro()}</p>

		{#each sections as section (section.title)}
			<section id={section.id} class="space-y-2">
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

		<p class="text-xs text-surface-400 pt-4">{m.terms_updated()}</p>
	</main>
</div>

<PublicFooter />
