<script lang="ts">
import {
    CircleOff,
    CirclePause,
    House,
    Link2Off,
    RefreshCw,
    TimerOff,
    TriangleAlert,
    WifiOff,
} from '@lucide/svelte';
import { onMount } from 'svelte';
import { get } from 'svelte/store';
import { apiFetch, apiUrl, ServerDownError } from '#lib/api.ts';
import InvitationCard from '#lib/components/InvitationCard.svelte';
import LoginForm from '#lib/components/LoginForm.svelte';
import PublicFooter from '#lib/components/PublicFooter.svelte';
import SignedInAs from '#lib/components/SignedInAs.svelte';
import StatusScreen from '#lib/components/StatusScreen.svelte';
import {
    forgetInvitation,
    JOIN_TOKEN_KEY,
    rememberInvitation,
} from '#lib/invitation.ts';
import * as m from '#lib/paraglide/messages.js';
import { auth, currentUser, userFanfares } from '#lib/stores/auth.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const token = page.params.token ?? '';

type Status =
    | 'loading'
    | 'signin'
    | 'ready'
    | 'expired'
    | 'invalid'
    | 'unavailable'
    | 'frozen'
    | 'failed';
let status = $state<Status>('loading');
let bandName = $state('');
let bandSlug = $state('');
let bandLogo = $state<string | null>(null);
let instruments = $state<{ id: string; kind: string }[]>([]);
let expiresAt = $state<string | null>(null);
/** Why the link could not be checked: no network, or a server that failed. */
let failure = $state<'offline' | 'server'>('server');

/** The error code of a refused response, or null when it has none. */
async function errorCode(response: Response): Promise<string | null> {
    try {
        const body = await response.json();
        return typeof body?.code === 'string' ? body.code : null;
    } catch {
        return null;
    }
}

/** What a refused link means: dead for good, frozen for now, or not checked
 *  at all (a 429, a 5xx), in which case the link may well be fine. */
async function refusal(response: Response): Promise<Status> {
    const code = await errorCode(response);
    if (code === 'band_not_accepting_members') return 'frozen';
    if (response.status === 404) return 'invalid';
    if (response.status === 410) {
        return code === 'band_unavailable' ? 'unavailable' : 'expired';
    }
    return 'failed';
}

/** Check the link, then show the invitation or why it cannot be used. */
async function check(): Promise<void> {
    status = 'loading';
    try {
        await load();
    } catch (err) {
        // Nothing says the link is bad: the device is offline, the server
        // failed, or something on the way answered instead of it.
        failure =
            err instanceof ServerDownError || navigator.onLine
                ? 'server'
                : 'offline';
        status = 'failed';
    }
}

/** Read the link and decide what to show. Throws when it cannot tell. */
async function load(): Promise<void> {
    const info = await apiFetch(`/api/invitations/link/${token}`);
    if (!info.ok) {
        status = await refusal(info);
        if (status === 'frozen' || status === 'failed') {
            // Kept when it is this link, so the sign-in steps bring the user
            // back to it: a frozen link works again once the band has cover,
            // and one that could not be checked may be fine. Another link
            // remembered earlier would lead the sign-in to the wrong band.
            if (sessionStorage.getItem(JOIN_TOKEN_KEY) !== token) {
                forgetInvitation();
            }
            if (status === 'failed') failure = 'server';
        } else {
            // A dead link is forgotten, or signing in would keep coming back
            // to it.
            forgetInvitation();
        }
        return;
    }

    const data = await info.json();
    bandName = data.fanfare.name;
    bandSlug = data.fanfare.slug;
    bandLogo = data.fanfare.logo;
    instruments = data.instruments;
    expiresAt = data.expires_at ?? null;
    // Remembered so the sign-in and identity steps can bring the user back,
    // and say on the way which band they are joining.
    rememberInvitation(token, { name: bandName, logo: bandLogo });

    // Signed out: the invitation is shown with the sign-in form, rather than
    // a bare login page that says nothing about why the user is there.
    // Asked to stay: on a 401 the auth store would otherwise leave for the
    // sign-in page, which is this very page. Forced: the profile kept on the
    // device would show the invitation to a session that has expired.
    const authed = await auth.check(true, { stayOnUnauthorized: true });
    if (!authed) {
        status = 'signin';
        return;
    }

    const user = get(currentUser);
    if (user && !user.name.trim()) {
        goto('/welcome');
        return;
    }

    // Already in the band: the link has nothing more to offer.
    if (get(userFanfares).some((f) => f.slug === bandSlug && !f.is_pending)) {
        forgetInvitation();
        goto(`/fanfare/${bandSlug}/activity`, { replace: true });
        return;
    }

    status = 'ready';
}

// Someone the band also invited by name answers that invitation, with its
// choices (a board seat or a member's place), rather than the link.
const personal = $derived(
    $userFanfares.find((f) => f.slug === bandSlug && f.is_pending),
);

// Once the personal invitation is answered it leaves the account's bands:
// joined, the band's feed opens; declined, the home page.
let answering = false;
$effect(() => {
    // Signed out meanwhile: the next account starts afresh.
    if (status !== 'ready') {
        answering = false;
        return;
    }
    if (personal) {
        answering = true;
        return;
    }
    if (!answering) return;
    answering = false;
    forgetInvitation();
    const joined = $userFanfares.some(
        (f) => f.slug === bandSlug && !f.is_pending,
    );
    goto(joined ? `/fanfare/${bandSlug}/activity` : '/', { replace: true });
});

/** The link was followed: open the band it joined. */
function joined(slug: string) {
    forgetInvitation();
    goto(`/fanfare/${slug}/activity`);
}

/** "Not now": back home. The link and a personal invitation stay valid, but
 *  signing in again no longer leads here. */
function dismiss() {
    forgetInvitation();
    goto('/');
}

onMount(check);

// Signed out while the form is up (by the footer, or by a session that ran
// out): the store comes back to this same page, which does not mount again.
$effect(() => {
    if (status === 'ready' && !$currentUser) status = 'signin';
});
</script>

<svelte:head>
	<title>{m.join_title()}</title>
</svelte:head>

{#snippet homeLink()}
	<a href="/" class="btn h-12 rounded-full preset-filled-primary-500">
		<House size={20} aria-hidden="true" />
		{m.errorPage_home()}
	</a>
{/snippet}

<main class="onboarding-screen p-4 medium:p-8 space-y-6">
	{#if status === 'loading'}
		<p class="text-center text-surface-600-400">{m.common_loading()}</p>
	{:else if status === 'frozen'}
		<!-- Not an error of the link: the band will take members again. -->
		<StatusScreen
			icon={CirclePause}
			tone="secondary"
			role="status"
			title={m.join_frozenTitle()}
			message={m.join_frozenHint()}
			actions={homeLink}
		/>
	{:else if status === 'expired'}
		<StatusScreen
			icon={TimerOff}
			tone="neutral"
			role="alert"
			title={m.join_expired()}
			message={m.join_expiredHint()}
			actions={homeLink}
		/>
	{:else if status === 'invalid'}
		<StatusScreen
			icon={Link2Off}
			tone="neutral"
			role="alert"
			title={m.join_invalid()}
			message={m.join_invalidHint()}
			actions={homeLink}
		/>
	{:else if status === 'unavailable'}
		<StatusScreen
			icon={CircleOff}
			tone="neutral"
			role="alert"
			title={m.join_unavailable()}
			message={m.join_unavailableHint()}
			actions={homeLink}
		/>
	{:else if status === 'failed'}
		<StatusScreen
			icon={failure === 'offline' ? WifiOff : TriangleAlert}
			tone={failure === 'offline' ? 'secondary' : 'primary'}
			role="alert"
			title={failure === 'offline' ? m.errorPage_offlineHeading() : m.join_checkFailed()}
			message={m.join_checkFailedHint()}
		>
			{#snippet actions()}
				<button type="button" class="btn h-12 rounded-full preset-filled-primary-500" onclick={check}>
					<RefreshCw size={20} aria-hidden="true" />
					{m.error_retry()}
				</button>
				<a href="/" class="btn h-12 rounded-full preset-outlined-surface-200-800">
					<House size={20} aria-hidden="true" />
					{m.errorPage_home()}
				</a>
			{/snippet}
		</StatusScreen>
	{:else if status === 'signin'}
		<header class="flex flex-col items-center gap-3 text-center">
			{#if bandLogo}
				<img src={apiUrl(bandLogo)} alt="" class="w-20 h-20 rounded-full object-cover" />
			{/if}
			<h1 class="text-2xl font-bold">
				<span class="block text-base font-normal text-surface-700-300">{m.join_invitedTo()}</span>
				{bandName}
			</h1>
			<p class="text-surface-700-300">{m.join_signInHint()}</p>
		</header>

		<LoginForm />
	{:else if personal}
		<!-- The same card as the invitation opened from the app. -->
		{#key personal.id}
			<InvitationCard fanfare={personal} headingLevel={1} ondismiss={dismiss} />
		{/key}
	{:else}
		<InvitationCard
			link={{ token, name: bandName, slug: bandSlug, logo: bandLogo, instruments, expiresAt }}
			headingLevel={1}
			onjoined={joined}
			ondismiss={dismiss}
		/>
	{/if}
</main>

{#if status === 'ready'}
	<!-- Joining with the wrong account is the mistake to catch here. -->
	<SignedInAs />
{:else}
	<PublicFooter />
{/if}
