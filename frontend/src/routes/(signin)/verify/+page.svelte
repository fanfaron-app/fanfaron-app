<script lang="ts">
import { onMount, tick } from 'svelte';
import { get } from 'svelte/store';
import { apiFetch } from '#lib/api.ts';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import JoiningBandHint from '#lib/components/JoiningBandHint.svelte';
import WaitNotice from '#lib/components/WaitNotice.svelte';
import { readApiError } from '#lib/errors.ts';
import { escapeHtml } from '#lib/html.ts';
import { invitationBand, signInHref } from '#lib/invitation.ts';
import { postAuthDestination } from '#lib/onboarding.ts';
import * as m from '#lib/paraglide/messages.js';
import { formatIdentifier } from '#lib/phone.ts';
import { saveSessionId } from '#lib/session-id.ts';
import { startSmsOtpListener, stopSmsOtpListener } from '#lib/sms.ts';
import { auth, currentUser } from '#lib/stores/auth.ts';
import { configState, loadConfig } from '#lib/stores/config.svelte.ts';
import { Countdown, formatWait, retryAfterSeconds } from '#lib/wait.svelte.ts';
import { goto } from '$app/navigation';

// Read once: the invitation does not change while the step is on screen.
const band = invitationBand();

let identifier = $state('');
let code = $state('');
let submitting = $state(false);
let error = $state('');
let formRef: HTMLFormElement | undefined = $state();
let resending = $state(false);
let resent = $state(false);
// Until the code may be sent again. After a sent code it only holds the
// button; after a refusal it also says why.
const resendWait = new Countdown();
let resendRefused = $state(false);
// Until a code may be tried again, after too many wrong ones.
const verifyWait = new Countdown();
const refusedWait = $derived(
    verifyWait.remaining > 0
        ? verifyWait.remaining
        : resendRefused
          ? resendWait.remaining
          : 0,
);

// The stored identifier is the raw login input (email or bare phone); show a
// prettified national number, emails unchanged. A bare national number is
// read in the server's default country, as the server read it.
const displayIdentifier = $derived(
    formatIdentifier(identifier, configState.defaultPhoneCountry),
);

onMount(() => {
    const stored = sessionStorage.getItem('login_identifier');
    if (!stored) {
        goto(signInHref());
        return;
    }
    identifier = stored;
    void loadConfig();

    // A code was just sent from the login page; reflect its resend cooldown.
    const retryUntil = Number(sessionStorage.getItem('login_retry_until') || 0);
    startCooldown(Math.ceil((retryUntil - Date.now()) / 1000));

    listenForCode();

    return () => {
        stopSmsOtpListener();
        resendWait.stop();
        verifyWait.stop();
    };
});

/** Fill in and send the code as soon as its SMS arrives. */
function listenForCode() {
    // An email brings no SMS, and a pending WebOTP request blocks other
    // credential requests on the page.
    if (identifier.includes('@')) return;
    void startSmsOtpListener(async (receivedCode) => {
        // Already sent by hand: sending it again would spend a used code.
        if (submitting) return;
        code = receivedCode;
        await tick();
        formRef?.requestSubmit();
    });
}

function startCooldown(seconds: number) {
    resendWait.start(seconds);
    if (seconds <= 0) return;
    sessionStorage.setItem(
        'login_retry_until',
        String(Date.now() + seconds * 1000),
    );
}

async function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    submitting = true;
    error = '';

    try {
        const response = await apiFetch('/api/auth/login/verify', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                identifier: identifier,
                code: code.trim(),
            }),
        });

        if (!response.ok) {
            const seconds = retryAfterSeconds(response);
            if (response.status === 429 && seconds) {
                verifyWait.start(seconds);
                return;
            }
            // Never echo the server's `detail`: it is written in English for
            // the API contract and the logs. A suspended account gets its own
            // message; any other failure is a wrong code or too many tries.
            if (response.status === 403) {
                error = await readApiError(response, m.verify_invalidCode);
                return;
            }
            error =
                response.status === 429
                    ? m.auth_tooManyRequests()
                    : m.verify_invalidCode();
            return;
        }

        const data = await response.json();
        await saveSessionId(data.session_id);
        sessionStorage.removeItem('login_identifier');
        sessionStorage.removeItem('login_retry_until');
        auth.reset();
        await auth.check(true);

        // A user with no name still has to complete the identity step.
        const user = get(currentUser);
        if (!user?.name.trim()) {
            goto('/welcome');
        } else {
            goto(postAuthDestination());
        }
    } catch {
        error = m.common_connectionError();
    } finally {
        submitting = false;
    }
}

function handleChangeIdentifier() {
    // Keep login_identifier so the login form pre-fills for correction.
    goto(signInHref());
}

async function handleResend() {
    resending = true;
    error = '';
    resent = false;

    try {
        const response = await apiFetch('/api/auth/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ identifier }),
        });

        if (!response.ok) {
            const seconds = retryAfterSeconds(response);
            if (response.status === 429 && seconds) {
                startCooldown(seconds);
                resendRefused = true;
                return;
            }
            // Same endpoint as the login page, so the same messages. A 429
            // without a code comes from nginx's own rate limit.
            error = await readApiError(
                response,
                response.status === 429
                    ? m.auth_tooManyRequests
                    : m.auth_failedToSendCode,
            );
            return;
        }

        const data = await response.json();
        resent = true;
        resendRefused = false;
        startCooldown(data.retry_after);
        listenForCode();
    } catch {
        error = m.common_connectionError();
    } finally {
        resending = false;
    }
}
</script>

<svelte:head>
	<title>{m.verify_title()}</title>
</svelte:head>

<section aria-labelledby="verify-heading" class="space-y-6">
	<div class="flex flex-col items-center text-center">
		<!-- When the user joins a band, show its logo, as the invitation page
		     did. The layout shows the app's logo otherwise. Decorative: the
		     text below gives the band's name. -->
		{#if band?.logo}
			<BandAvatar logo={band.logo} name={band.name} size={80} class="mb-3" />
		{/if}
		<h1 id="verify-heading" class="text-2xl font-bold mb-2">{m.verify_heading()}</h1>
		<div class="mb-2"><JoiningBandHint /></div>
		<p class="text-surface-600-400">
			{@html m.verify_codeSentTo({ identifier: escapeHtml(displayIdentifier) })}
		</p>
		<button
			type="button"
			onclick={handleChangeIdentifier}
			class="text-primary-800-200 text-sm hover:underline mt-1"
		>
			{m.verify_changeIdentifier()}
		</button>
	</div>

	<form bind:this={formRef} onsubmit={handleSubmit} class="space-y-4">
		<label class="label">
			<span class="field-label">{m.verify_codeLabel()}</span>
			<!-- svelte-ignore a11y_autofocus -->
			<input
				type="text"
				inputmode="numeric"
				autocomplete="one-time-code"
				bind:value={code}
				placeholder="123456"
				required
				autofocus
				maxlength="6"
				pattern="[0-9]*"
				enterkeyhint="send"
				class="input text-center text-3xl tracking-widest py-3"
				aria-invalid={!!error}
				aria-describedby={error || refusedWait ? 'verify-error' : undefined}
			/>
		</label>

		{#if refusedWait}
			<WaitNotice id="verify-error" remaining={refusedWait} />
		{:else if error}
			<p id="verify-error" class="text-error-600-400 text-sm" role="alert">{error}</p>
		{/if}

		<div aria-live="polite" class="sr-only">
			{#if submitting}
				{m.verify_verifyingAriaLive()}
			{/if}
		</div>

		<button
			type="submit"
			disabled={submitting || verifyWait.remaining > 0 || code.length !== 6}
			class="btn preset-filled-primary-500 w-full text-lg py-3"
		>
			{submitting ? m.verify_verifying() : m.verify_verify()}
		</button>
	</form>

	<p class="text-sm text-surface-600-400 text-center">
		{m.verify_didntReceive()}
		<button
			type="button"
			onclick={handleResend}
			disabled={resending || resendWait.remaining > 0}
			class="text-primary-800-200 hover:underline disabled:text-surface-400 disabled:no-underline"
		>
			{#if resending}
				{m.auth_sending()}
			{:else if resendWait.remaining > 0}
				{m.verify_resendIn({ wait: formatWait(resendWait.remaining) })}
			{:else}
				{m.verify_resend()}
			{/if}
		</button>
	</p>

	<div aria-live="polite">
		{#if resent}
			<p class="text-success-600-400 text-sm text-center">{m.verify_codeResent()}</p>
		{/if}
	</div>
</section>
