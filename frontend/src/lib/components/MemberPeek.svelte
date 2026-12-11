<script lang="ts">
import {
    ChevronRight,
    Copy,
    Mail,
    MessageSquare,
    Phone,
    UserRound,
} from '@lucide/svelte';
import { Dialog } from '@skeletonlabs/skeleton-svelte';
import { createQuery } from '@tanstack/svelte-query';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import MemberBadge from '#lib/components/MemberBadge.svelte';
import Sheet from '#lib/components/Sheet.svelte';
import ZoomableAvatar from '#lib/components/ZoomableAvatar.svelte';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { memberPeek } from '#lib/member-peek.svelte.ts';
import * as m from '#lib/paraglide/messages.js';
import { formatPhone } from '#lib/phone.ts';
import type { MusicianItem } from '#lib/queries/musicians.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import { toaster } from '#lib/toast.ts';
import { afterNavigate } from '$app/navigation';

const person = $derived(memberPeek.person);
const slug = $derived(memberPeek.slug);

// The member list the Musicians page reads: usually in cache already, so the
// card opens without a request and works offline. It adds what the tapped
// place does not carry: the instrument and the role.
const members = createQuery(() => ({
    ...musiciansOptions(slug),
    enabled: memberPeek.open && !!slug,
}));

const musician = $derived(
    members.data?.find((mu) => mu.id === person?.musicianId) ?? null,
);
// The tapped place knows it even when the member list does not: a plain member
// is not served those who left.
const hasLeft = $derived(!!person?.hasLeft || !!musician?.has_left);
const viewerIsBoard = $derived(
    $userFanfares.find((f) => f.slug === slug)?.is_board ?? false,
);

/** The tapped place's value when it gave one, else the member list's. A null
 *  given there is an answer (hidden), not a gap. */
function known<T>(given: T | null | undefined, listed: T | null | undefined) {
    return given !== undefined ? given : (listed ?? null);
}
const avatar = $derived(known(person?.avatar, musician?.avatar));
const email = $derived(known(person?.email, musician?.email));
const phone = $derived(known(person?.phone, musician?.phone));

const actionCount = $derived((phone ? 2 : 0) + (email ? 1 : 0));
// Details the tapped place did not give come from the member list. Until it
// answers they are unknown, which is not the same as not shared.
const contactsUnknown = $derived(
    !!person &&
        (person.email === undefined || person.phone === undefined) &&
        !members.data,
);
// Literal class names, so Tailwind's scanner finds them.
const ACTION_COLUMNS: Record<number, string> = {
    1: 'grid-cols-1',
    2: 'grid-cols-2',
    3: 'grid-cols-3',
};

/** Put a phone number or an address on the clipboard. */
async function copy(text: string) {
    try {
        await navigator.clipboard.writeText(text);
        toaster.success({ description: m.memberPeek_copied() });
    } catch {
        // Clipboard refused (permissions, insecure context).
        toaster.error({ description: m.memberPeek_copyFailed() });
    }
}

/** Close the card. */
function close() {
    memberPeek.open = false;
}

// The card belongs to the page it was opened on: a back gesture or any other
// navigation closes it. This also runs on mount, so a card left open when the
// band layout went away does not come back with it.
afterNavigate(close);
</script>

<!-- A bottom sheet on a phone, a centered dialog from `medium` up. -->
<Sheet open={memberPeek.open} width="sm" onclose={close}>
	<div class="flex flex-col gap-4">
				{#if person}
					<div class="flex flex-col items-center gap-2.5">
						{#if avatar}
							<ZoomableAvatar {avatar} name={person.name} size="lg" />
						{:else}
							<div class="size-28 rounded-full bg-surface-200-800 grid place-items-center text-surface-500" aria-hidden="true">
								<UserRound size={56} />
							</div>
						{/if}
						<!-- Skeleton renders the title as a div; a dialog's title
						     is a heading, and screen readers navigate by those. -->
						<Dialog.Title role="heading" aria-level={2} class="text-xl font-bold text-center">{person.name}</Dialog.Title>
						{#if musician || hasLeft}
							<div class="flex flex-wrap justify-center gap-2">
								{#if musician?.primary_instrument}
									<span class="badge preset-tonal text-xs gap-1.5">
										<InstrumentIcon kind={musician.primary_instrument.kind} size={16} />
										{instrumentKindLabel(musician.primary_instrument.kind)}
									</span>
								{/if}
								<MemberBadge left={hasLeft} board={musician?.is_board} guest={musician?.role === 'GUEST'} />
							</div>
						{/if}
					</div>

					{#if actionCount > 0 && !contactsUnknown}
						<div class="grid {ACTION_COLUMNS[actionCount]} gap-2">
							{#if phone}
								<a href="tel:{phone}" class="h-16 rounded-2xl preset-tonal-primary flex flex-col items-center justify-center gap-1 text-sm font-semibold press-instant">
									<Phone size={20} />{m.memberPeek_call()}
								</a>
								<a href="sms:{phone}" class="h-16 rounded-2xl preset-tonal-primary flex flex-col items-center justify-center gap-1 text-sm font-semibold press-instant">
									<MessageSquare size={20} />{m.memberPeek_sms()}
								</a>
							{/if}
							{#if email}
								<a href="mailto:{email}" class="h-16 rounded-2xl preset-tonal-primary flex flex-col items-center justify-center gap-1 text-sm font-semibold press-instant">
									<Mail size={20} />{m.memberPeek_email()}
								</a>
							{/if}
						</div>
					{/if}

					<div class="flex flex-col">
						{#if contactsUnknown}
							{#if members.isError}
								<p class="rounded-xl bg-surface-200-800 px-4 py-3.5 text-sm text-center text-surface-700-300">
									{m.memberPeek_contactsUnavailable()}
								</p>
							{:else}
								<div class="skeleton-delayed space-y-2" aria-hidden="true">
									<div class="h-16 rounded-2xl bg-surface-200-800 animate-pulse"></div>
									<div class="h-14 rounded-lg bg-surface-200-800 animate-pulse"></div>
								</div>
							{/if}
						{/if}
						{#if phone && !contactsUnknown}
							<div class="flex items-center gap-3.5 min-h-14 pl-2">
								<Phone size={20} class="shrink-0 text-surface-600-400" />
								<div class="min-w-0 flex-1">
									<p class="truncate">{formatPhone(phone)}</p>
									<p class="text-xs text-surface-600-400">{m.memberPeek_phone()}</p>
								</div>
								<button
									type="button"
									class="btn-icon hover:preset-tonal shrink-0"
									aria-label={m.memberPeek_copyPhone()}
									onclick={() => copy(phone ?? '')}
								>
									<Copy size={18} />
								</button>
							</div>
						{/if}
						{#if email && !contactsUnknown}
							<div class="flex items-center gap-3.5 min-h-14 pl-2">
								<Mail size={20} class="shrink-0 text-surface-600-400" />
								<div class="min-w-0 flex-1">
									<p class="truncate">{email}</p>
									<p class="text-xs text-surface-600-400">{m.memberPeek_email()}</p>
								</div>
								<button
									type="button"
									class="btn-icon hover:preset-tonal shrink-0"
									aria-label={m.memberPeek_copyEmail()}
									onclick={() => copy(email ?? '')}
								>
									<Copy size={18} />
								</button>
							</div>
						{/if}
						{#if actionCount === 0 && !contactsUnknown}
							<p class="rounded-xl bg-surface-200-800 px-4 py-3.5 text-sm text-center text-surface-700-300">
								{hasLeft
									? m.memberPeek_leftBand({ name: person.name })
									: m.memberPeek_nothingShared({ name: person.name })}
							</p>
						{/if}
						{#if viewerIsBoard && musician}
							<hr class="hr my-1" />
							<a
								href="/fanfare/{slug}/settings/members/{musician.id}"
								class="relative row-press flex items-center gap-3.5 min-h-14 pl-2 pr-3 rounded-lg hover:bg-surface-200-800"
								onclick={close}
							>
								<UserRound size={20} class="shrink-0 text-surface-600-400" />
								<span class="flex-1">{m.memberPeek_memberPage()}</span>
								<ChevronRight size={18} class="text-surface-600-400" />
							</a>
						{/if}
					</div>
				{/if}
	</div>
</Sheet>
