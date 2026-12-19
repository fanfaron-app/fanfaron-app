<script lang="ts">
import { Capacitor } from '@capacitor/core';
import PublicFooter from '#lib/components/PublicFooter.svelte';
import PublicPageHeader from '#lib/components/PublicPageHeader.svelte';
import { CONTACT_EMAIL } from '#lib/contact.ts';
import * as m from '#lib/paraglide/messages.js';
import { PUBLISHER as publisher, telHref } from '#lib/publisher.ts';

// The same in every language, so kept out of the messages.
const host = {
    name: 'Yaal Coop (SAS)',
    address: 'Bâtiment 19 est, 16 rue des Terres Neuves, 33130 Bègles, France',
    phone: '+33 9 78 80 93 18',
};

const notes = [
    {
        title: m.legal_notice_title,
        body: () => m.legal_notice_body({ email: CONTACT_EMAIL }),
    },
    { title: m.legal_privacy_title, body: m.legal_privacy_body },
    // The native apps say nothing of payment.
    ...(!Capacitor.isNativePlatform()
        ? [{ title: m.legal_sales_title, body: m.legal_sales_body }]
        : []),
    { title: m.legal_source_title, body: m.legal_source_body },
];
</script>

<svelte:head>
	<title>{m.legal_title()}</title>
</svelte:head>

<div class="min-h-dvh bg-surface-50-950">
	<PublicPageHeader title={m.legal_heading()} />

	<main class="container mx-auto max-w-3xl p-4 pb-12 space-y-6 text-sm text-surface-600-400 leading-relaxed [&_a]:underline [&_a]:font-medium">
		<section class="space-y-2">
			<h2 class="text-base font-semibold text-surface-950-50">{m.legal_publisher_title()}</h2>
			<p>{m.legal_publisher_body({ name: publisher.name })}</p>
			<dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
				<dt>{m.legal_address()}</dt>
				<dd>{publisher.address}</dd>
				<dt>{m.legal_phone()}</dt>
				<dd><a href={telHref(publisher.phone)}>{publisher.phone}</a></dd>
				<dt>{m.legal_email()}</dt>
				<dd><a href="mailto:{publisher.email}">{publisher.email}</a></dd>
				<dt>{m.legal_siren()}</dt>
				<dd>{publisher.siren}</dd>
			</dl>
			<p>{m.pricing_vat()}</p>
		</section>

		<section class="space-y-2">
			<h2 class="text-base font-semibold text-surface-950-50">{m.legal_director_title()}</h2>
			<p>{publisher.name}</p>
		</section>

		<section class="space-y-2">
			<h2 class="text-base font-semibold text-surface-950-50">{m.legal_host_title()}</h2>
			<p>{host.name}</p>
			<dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
				<dt>{m.legal_address()}</dt>
				<dd>{host.address}</dd>
				<dt>{m.legal_phone()}</dt>
				<dd><a href={telHref(host.phone)}>{host.phone}</a></dd>
			</dl>
		</section>

		{#each notes as note (note.title)}
			<section class="space-y-2">
				<h2 class="text-base font-semibold text-surface-950-50">{note.title()}</h2>
				<p>{@html note.body()}</p>
			</section>
		{/each}
	</main>
</div>

<PublicFooter legal={false} />
