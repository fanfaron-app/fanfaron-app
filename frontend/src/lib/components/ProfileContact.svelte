<script lang="ts">
import { ChevronRight, Mail, Phone, Plus } from '@lucide/svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import * as m from '#lib/paraglide/messages.js';
import { formatPhone } from '#lib/phone.ts';
import { currentUser } from '#lib/stores/auth.ts';

// The two ways to sign in, each opening its own page to add or change it. A
// missing one says why it is worth adding: the other is the way back in.
const email = $derived($currentUser?.email ?? null);
const phone = $derived(
    $currentUser?.phone ? formatPhone($currentUser.phone) : null,
);
</script>

<PageHeader title={m.settings_contact()} backHref="/settings" />

<section class="space-y-4">
	<p class="text-sm text-surface-600-400">{m.settings_contactIntro()}</p>

	<nav aria-label={m.settings_contact()} class="card preset-outlined-surface-500 overflow-hidden divide-y divide-surface-200-800">
		{@render identity('/settings/email', Mail, m.profile_email(), email, m.identity_addEmail(), m.settings_addEmailHint())}
		{@render identity('/settings/phone', Phone, m.profile_phone(), phone, m.identity_addPhone(), m.settings_addPhoneHint())}
	</nav>
</section>

{#snippet identity(href: string, Icon: typeof Mail, label: string, value: string | null, addLabel: string, addHint: string)}
	<a
		{href}
		class="flex gap-4 min-h-16 px-4 py-2.5 hover:bg-surface-100-900 active:bg-surface-200-800 transition-colors {value ? 'items-center' : 'items-start'}"
	>
		{#if value}
			<Icon size={22} class="shrink-0 text-surface-600-400" />
			<span class="flex-1 min-w-0">
				<span class="block text-xs text-surface-600-400">{label}</span>
				<span class="block truncate">{value}</span>
			</span>
		{:else}
			<Plus size={22} class="shrink-0 mt-0.5" />
			<span class="flex-1 min-w-0">
				<span class="block font-medium">{addLabel}</span>
				<span class="block text-xs text-surface-600-400">{addHint}</span>
			</span>
		{/if}
		<ChevronRight size={16} class="shrink-0 self-center text-surface-400" />
	</a>
{/snippet}
