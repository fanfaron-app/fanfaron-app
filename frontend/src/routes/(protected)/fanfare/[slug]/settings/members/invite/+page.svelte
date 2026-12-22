<script lang="ts">
import { Check, Crown, RefreshCw, UserX } from '@lucide/svelte';
import { createMutation } from '@tanstack/svelte-query';
import { untrack } from 'svelte';
import { siteUrl } from '#lib/api.ts';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import SegmentedChoice from '#lib/components/SegmentedChoice.svelte';
import { createBandHref, mayCreateBand } from '#lib/demo.ts';
import { WriteError, writeErrorMessage } from '#lib/errors.ts';
import { displayLocale } from '#lib/format.ts';
import { roleLabel } from '#lib/members.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { formatIdentifier } from '#lib/phone.ts';
import { family, followUp } from '#lib/query.ts';
import { currentUser, userFanfares } from '#lib/stores/auth.ts';
import { configState } from '#lib/stores/config.svelte.ts';
import { coarsePointer } from '#lib/stores/device.ts';
import { readOnlyBand } from '#lib/stores/readOnlyBand.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const slug = $derived(page.params.slug as string);
const onboarding = $derived(page.url.searchParams.get('onboarding') === '1');
// The demo's musicians are made up: nobody real is invited into it.
const isDemo = $derived(!!$userFanfares.find((f) => f.slug === slug)?.is_demo);

let identifier = $state('');
// The role offered. A board seat waits for the person to accept it.
let role = $state<'MEMBER' | 'BOARD'>('MEMBER');
let error = $state('');
// Who was invited from this screen and how they were told, shown back while
// onboarding.
let sentTo = $state<{ identifier: string; by: 'email' | 'sms' }[]>([]);

let inviteLink = $state('');
let expiresLabel = $state('');
let linkError = $state('');
let copied = $state(false);
let showResetDialog = $state(false);

/** The band's shareable invite link, as the server answers it. */
interface InviteLink {
    token: string;
    expires_at: string;
}

/** Show an invite link and when it expires. */
function showLink(link: InviteLink) {
    inviteLink = siteUrl(`/join/${link.token}`);
    const date = new Date(link.expires_at).toLocaleDateString(displayLocale(), {
        day: 'numeric',
        month: 'long',
    });
    expiresLabel = m.invite_linkExpires({ date });
}

/** The path of the band's invite link. */
function linkPath(bandSlug: string): string {
    return `/api/fanfare/${bandSlug}/invitations/link`;
}

// The server answers the band's current link, or mints one. The page stays
// open across a scope switch, so each call carries its band, and an answer
// for a band no longer shown is dropped: its link must not be shared as this
// band's.
const linkMutation = createMutation(() => ({
    mutationFn: (bandSlug: string) =>
        writeJson<InviteLink>('POST', linkPath(bandSlug)),
    onSuccess: (link: InviteLink, bandSlug: string) => {
        if (bandSlug === slug) showLink(link);
    },
    onError: (_err: Error, bandSlug: string) => {
        if (bandSlug === slug) linkError = m.invite_linkFailed();
    },
}));

// Cut the current link, then mint the replacement the page displays.
const resetLinkMutation = createMutation(() => ({
    mutationFn: async (bandSlug: string) => {
        await writeJson('DELETE', linkPath(bandSlug));
        return writeJson<InviteLink>('POST', linkPath(bandSlug));
    },
    onSuccess: (link: InviteLink, bandSlug: string) => {
        if (bandSlug === slug) showLink(link);
    },
    onError: (_err: Error, bandSlug: string) => {
        if (bandSlug === slug) linkError = m.invite_linkFailed();
    },
}));

/** Mint (or fetch) this band's shareable invite link. Runs on its own when the
 *  page opens, so it says why rather than toasting: a read-only band takes
 *  nobody, and offline there is nothing to fetch. */
function loadInviteLink(bandSlug: string) {
    if (isDemo) return;
    if ($readOnlyBand !== null) {
        linkError = m.apiError_bandNotAcceptingMembers();
        return;
    }
    if (writesBlocked()) return;
    linkError = '';
    inviteLink = '';
    expiresLabel = '';
    linkMutation.mutate(bandSlug);
}

// On a scope switch that keeps this sub-route the page persists, so re-fetch
// the link and clear the per-band form for the new band. Only the slug is
// tracked: the mutation's own state must not run this again.
$effect(() => {
    const bandSlug = slug;
    untrack(() => {
        identifier = '';
        role = 'MEMBER';
        sentTo = [];
        error = '';
        copied = false;
        loadInviteLink(bandSlug);
    });
});

/** Cut the current link and show its replacement. The old link goes away
 *  at once: it is about to stop working and must not be shared. */
/** Replace the link with a new one. The dialog waits for it. A failure closes
 *  it all the same: the old link may be gone already, so the page says so in
 *  place of the link. */
async function resetInviteLink(): Promise<void> {
    if (writesBlocked()) return;
    if (resetLinkMutation.isPending) return;
    linkError = '';
    inviteLink = '';
    expiresLabel = '';
    copied = false;
    await resetLinkMutation.mutateAsync(slug).catch(() => {});
}

let linkText: HTMLElement | undefined = $state();
// The scheme is shown muted, but kept: a link copied by hand must still open
// the app.
const linkScheme = $derived(/^https?:\/\//.exec(inviteLink)?.[0] ?? '');

/** Copy the full invite link, or select it when the clipboard is refused. */
async function copyLink() {
    try {
        await navigator.clipboard.writeText(inviteLink);
    } catch {
        // No clipboard access (an insecure context, a refused permission):
        // select the link so it can be copied by hand.
        if (linkText) window.getSelection()?.selectAllChildren(linkText);
        return;
    }
    copied = true;
    setTimeout(() => {
        copied = false;
    }, 2000);
}

async function shareLink() {
    try {
        const { Share } = await import('@capacitor/share');
        await Share.share({
            title: page.data.fanfare.name,
            text: m.invite_shareText({ band: page.data.fanfare.name }),
            url: inviteLink,
        });
    } catch {
        // Web without the Share API, or the user cancelled: fall back to copy.
        await copyLink();
    }
}

/** How an invitation went out. A phone number answered `email` means the SMS
 *  was refused and the account's own address was used instead. */
function sentMessage(sent: { identifier: string; by: 'email' | 'sms' }) {
    const identifier = formatIdentifier(
        sent.identifier,
        configState.defaultPhoneCountry,
    );
    if (sent.by === 'sms')
        return m.musicians_invitationSentBySms({ identifier });
    if (sent.identifier.includes('@')) {
        return m.musicians_invitationSentByEmail({ identifier });
    }
    return m.musicians_invitationSentByEmailFallback({ identifier });
}

/** Why an invitation was refused. A 422 carries pydantic's error list
 *  rather than a code, and a 429 a limit the invitee has nothing to do with. */
function inviteErrorMessage(err: unknown): string {
    if (err instanceof WriteError && err.status === 422) {
        return m.invite_invalidIdentifier();
    }
    if (err instanceof WriteError && err.status === 429) {
        return m.invite_tooMany();
    }
    return writeErrorMessage(err, m.musicians_failedToInvite);
}

/** Who is invited, and to which band: the page may switch band meanwhile. */
interface Invitation {
    bandSlug: string;
    invited: string;
    offered: 'MEMBER' | 'BOARD';
}

// The roster lists the invitee as pending. Every band's roster is invalidated:
// the options follow the band shown, which may have changed since the call.
const inviteMutation = createMutation(() => ({
    mutationFn: ({ bandSlug, invited, offered }: Invitation) =>
        writeJson<{ sent_by: 'email' | 'sms' }>(
            'POST',
            `/api/fanfare/${bandSlug}/musicians/invite`,
            { identifier: invited, role: offered },
        ),
    meta: { invalidates: [family('musicians')] },
    onSuccess: (answer, { bandSlug, invited }) => {
        if (bandSlug !== slug) return;
        if (!onboarding) {
            return followUp(goto(`/fanfare/${slug}/settings/members`));
        }
        sentTo = [...sentTo, { identifier: invited, by: answer.sent_by }];
        // Back to a member's place: the next person is rarely for the board.
        if (identifier.trim() === invited) {
            identifier = '';
            role = 'MEMBER';
        }
    },
    onError: (err: Error, { bandSlug }) => {
        if (bandSlug === slug) error = inviteErrorMessage(err);
    },
}));

/** Invite the address or number typed. */
function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (writesBlocked()) return;
    if (inviteMutation.isPending) return;
    error = '';
    // Taken now: the field may already hold the next address by the time the
    // answer comes back.
    inviteMutation.mutate({
        bandSlug: slug,
        invited: identifier.trim(),
        offered: role,
    });
}
</script>

<svelte:head>
	<title>{m.musicians_inviteMusician()} - {page.data.fanfare.name} - Fanfaron</title>
</svelte:head>

<!-- A new link is rarely needed and breaks the one already sent: an action of
     the page, behind a confirmation. -->
<PageHeader
	title={onboarding ? m.invite_welcomeHeading() : m.musicians_inviteMusician()}
	backHref={onboarding ? `/fanfare/${slug}/activity` : `/fanfare/${slug}/settings/members`}
	actions={inviteLink && !linkError && !isDemo
		? [
				{
					icon: RefreshCw,
					label: m.invite_linkReset(),
					onclick: () => (showResetDialog = true),
					opensDialog: true,
				},
			]
		: []}
/>

{#if isDemo}
<EmptyState icon={UserX} message={m.demo_noInviteTitle()}>
	<p class="max-w-sm text-sm">{m.demo_noInviteText()}</p>
	<div class="flex flex-col gap-2 w-full max-w-xs">
		{#if mayCreateBand($currentUser)}
			<a href={createBandHref($userFanfares)} class="btn preset-filled-primary-500">{m.demo_createBand()}</a>
		{/if}
		<a href="/fanfare/{slug}/activity" class="btn preset-tonal">{m.demo_backToDemo()}</a>
	</div>
</EmptyState>
{:else}
<section class="space-y-4">
	<!-- Shareable link: the fastest way to bring a whole band in. -->
	<div class="card preset-outlined-surface-200-800 p-4 space-y-3">
		<div class="flex items-start gap-1">
			<div class="min-w-0 flex-1">
				<h2 class="text-sm font-semibold">{m.invite_linkHeading()}</h2>
				<p class="text-sm text-surface-600-400">{m.invite_linkHint()}{#if expiresLabel}{' '}{expiresLabel}{/if}</p>
			</div>
		</div>

		{#if linkError}
			<p class="text-error-600-400 text-sm" role="alert">{linkError}</p>
		{:else}
			<!-- Native share is a pointer question, not a width one: it was
			     hidden past a breakpoint, which made it vanish on a touch
			     tablet that has a share sheet and appear in a narrow desktop
			     window that does not. Whichever of the two is offered first
			     is the main action of the screen. With a mouse, Copy is the
			     only one, so it sits beside the link at its own width. -->
			<div class={$coarsePointer ? 'space-y-3' : 'flex items-center gap-2'}>
				<!-- Shown as text, not as a field: nothing is typed in it. -->
				<dl class="min-w-0 flex-1">
					<dt class="sr-only">{m.invite_linkLabel()}</dt>
					<dd bind:this={linkText} class="min-h-10 rounded-base bg-surface-100-900 px-3 py-2.5 font-mono text-sm break-all"><span class="text-surface-600-400">{linkScheme}</span>{inviteLink.slice(linkScheme.length)}</dd>
				</dl>
				{#if $coarsePointer}
					<div class="flex gap-2">
						<button type="button" class="btn preset-filled-primary-500 flex-1" disabled={!inviteLink} onclick={shareLink}>
							{m.invite_share()}
						</button>
						<button type="button" class="btn preset-tonal flex-1" disabled={!inviteLink} onclick={copyLink}>
							{copied ? m.common_copied() : m.common_copy()}
						</button>
					</div>
				{:else}
					<button type="button" class="btn preset-filled-primary-500 shrink-0" disabled={!inviteLink} onclick={copyLink}>
						{copied ? m.common_copied() : m.common_copy()}
					</button>
				{/if}
			</div>
		{/if}
	</div>

	<!-- Invite one person by email or phone. -->
	<form onsubmit={handleSubmit} class="card preset-outlined-surface-200-800 p-4 space-y-3">
		<h2 class="text-sm font-semibold">{m.invite_byContact()}</h2>
		<div class="space-y-1">
			<label for="invite-identifier" class="field-label">{m.musicians_emailOrPhone()}</label>
			<div class="flex gap-2">
				<!-- Most invitations are e-mail addresses: the keyboard offers
				     the @, and nothing capitalises or corrects them. A phone
				     number types as well as on the text keyboard. -->
				<input
					id="invite-identifier"
					type="text"
					inputmode="email"
					autocapitalize="off"
					autocorrect="off"
					spellcheck="false"
					bind:value={identifier}
					required
					enterkeyhint="send"
					class="input flex-1 min-w-0"
					aria-invalid={!!error}
					aria-describedby={error ? 'invite-error' : undefined}
				/>
				<button
					use:writeGuard
					type="submit"
					class="btn preset-tonal shrink-0"
					disabled={inviteMutation.isPending || !identifier.trim()}
				>
					{inviteMutation.isPending ? m.musicians_sending() : m.musicians_invite()}
				</button>
			</div>
		</div>

		<!-- The same control as the role on a musician's card. -->
		<fieldset class="space-y-1">
			<legend id="invite-role" class="field-label mb-1">{m.musicians_roleLabel()}</legend>
			<SegmentedChoice
				labelledby="invite-role"
				options={[
					{ value: 'MEMBER', label: roleLabel('MEMBER') },
					{ value: 'BOARD', label: roleLabel('BOARD'), icon: Crown },
				]}
				value={role}
				onchange={(value) => (role = value)}
			/>
			{#if role === 'BOARD'}
				<p class="text-xs text-surface-500">{m.invite_boardHint()}</p>
			{/if}
		</fieldset>

		{#if error}
			<p id="invite-error" class="text-error-600-400 text-sm" role="alert">{error}</p>
		{/if}

		<!-- Present before the first invitation, so that one is announced too. -->
		<div role="status">
			{#if sentTo.length > 0}
				<ul class="space-y-1 text-sm text-success-700-300">
					{#each sentTo as sent, i (i)}
						<li class="flex items-center gap-2">
							<Check size={16} class="shrink-0" aria-hidden="true" />
							<span class="min-w-0 wrap-anywhere">{sentMessage(sent)}</span>
						</li>
					{/each}
				</ul>
			{/if}
		</div>
	</form>

	{#if onboarding}
		<a href="/fanfare/{slug}/activity" class="btn preset-tonal w-full">
			{m.invite_goToBand()}
		</a>
	{/if}
</section>
{/if}

<ConfirmDialog
	bind:open={showResetDialog}
	title={m.invite_linkResetTitle()}
	description={m.invite_linkResetConfirm()}
	confirmLabel={m.invite_linkReset()}
	confirmClass="btn preset-filled-warning-500"
	onConfirm={resetInviteLink}
/>
