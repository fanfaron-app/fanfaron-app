<script lang="ts">
import { Capacitor } from '@capacitor/core';
import { CircleAlert } from '@lucide/svelte';
import { onMount, tick, untrack } from 'svelte';
import { apiFetch } from '#lib/api.ts';
import WaitNotice from '#lib/components/WaitNotice.svelte';
import { readApiError } from '#lib/errors.ts';
import * as m from '#lib/paraglide/messages.js';
import { isValidPhone } from '#lib/phone.ts';
import { configState, loadConfig } from '#lib/stores/config.svelte.ts';
import { Countdown, retryAfterSeconds, waitKey } from '#lib/wait.svelte.ts';
import { goto } from '$app/navigation';

// Asks for an email or phone number and sends the login code. Shared by the
// home page and an invitation link opened while signed out.
//
// One field cannot bring up the right keyboard for both, so the form asks for
// one of them, with a button to switch to the other.
type Field = 'tel' | 'email';

/** Where the device keeps the field its last login used. */
const LAST_FIELD_KEY = 'login_field';

/** The field an identifier goes in. */
function fieldOf(value: string): Field {
    return value.includes('@') ? 'email' : 'tel';
}

/** The field to offer first: the one this device last logged in with, else a
 *  phone number on a phone or a tablet and an email on a computer. */
function defaultField(): Field {
    try {
        const last = localStorage.getItem(LAST_FIELD_KEY);
        if (last === 'tel' || last === 'email') return last;
    } catch {
        // Storage can be blocked: the device decides.
    }
    return Capacitor.isNativePlatform() ||
        window.matchMedia('(pointer: coarse)').matches
        ? 'tel'
        : 'email';
}

/** The identifier sent last, when coming back from /verify to correct it. */
function returningIdentifier(): string {
    try {
        return sessionStorage.getItem('login_identifier') ?? '';
    } catch {
        return '';
    }
}

// Coming back to correct the identifier pre-fills it, in its field.
const returning = returningIdentifier();
let identifier = $state(returning);
let chosen = $state<Field>(returning ? fieldOf(returning) : defaultField());
let submitting = $state(false);
let error = $state('');
let input = $state<HTMLInputElement>();

// Without SMS a phone number cannot log in, so only the email is asked for.
const field = $derived<Field>(configState.smsEnabled ? chosen : 'email');

// A refusal that says how long to wait holds the button until then. Only for
// the identifier it was given for: another one gets its own answer.
const wait = new Countdown();
const waiting = $derived(wait.holds(waitKey(identifier)));
$effect(() => () => wait.stop());

// The region a phone number without a country code is read in, as the
// server reads it.
const region = $derived(configState.defaultPhoneCountry);
// What the code comes by, and that it also opens an account, under the
// field. No example number: the field reads any usual way of writing one,
// and the error says how to fix a refused one.
const hint = $derived(
    field === 'email'
        ? m.auth_verificationHintEmail()
        : m.auth_verificationHintSms(),
);

onMount(() => {
    void loadConfig();
});

// The field can change while it has the focus: an email address typed in the
// phone field, or SMS turning out to be off. Focus it again so the keyboard
// follows.
let shownField = untrack(() => field);
$effect(() => {
    const current = field;
    if (current === shownField) return;
    shownField = current;
    untrack(() => {
        if (input && document.activeElement === input) {
            input.blur();
            input.focus();
        }
    });
});

/** Offer the other field, empty, with its keyboard. */
async function switchField() {
    chosen = field === 'tel' ? 'email' : 'tel';
    identifier = '';
    error = '';
    await tick();
    input?.focus();
}

/** An email address typed or pasted in the phone field moves to the email
 *  field. Typing also takes the error away, so the hint comes back. */
function handleInput(e: Event & { currentTarget: HTMLInputElement }) {
    error = '';
    if (field === 'tel' && e.currentTarget.value.includes('@'))
        chosen = 'email';
}

/** Show an error found before sending. Clearing it first mounts the alert
 *  again, so a screen reader announces the same error a second time. */
async function refuse(message: string) {
    error = '';
    await tick();
    error = message;
}

/** Keep the field of the identifier that got a code, to offer it first next
 *  time. A phone number typed in the email field counts as a phone number. */
function rememberField() {
    if (!configState.smsEnabled) return;
    try {
        localStorage.setItem(LAST_FIELD_KEY, fieldOf(identifier));
    } catch {
        // Storage can be blocked: the device decides next time.
    }
}

async function handleSubmit(e: SubmitEvent) {
    e.preventDefault();

    // The button stays enabled, so an empty field says what it wants.
    if (!identifier.trim()) {
        await refuse(
            field === 'tel'
                ? m.auth_identifierRequiredPhone()
                : m.auth_identifierRequiredEmail(),
        );
        return;
    }

    // SMS off: a phone number cannot get a code. Anything else goes to the
    // server, which says whether it is an email address.
    if (
        !configState.smsEnabled &&
        !identifier.includes('@') &&
        isValidPhone(identifier, region)
    ) {
        await refuse(m.auth_smsUnavailable());
        return;
    }

    if (field === 'tel' && !isValidPhone(identifier, region)) {
        await refuse(m.auth_invalidPhone());
        return;
    }

    submitting = true;
    error = '';

    try {
        const response = await apiFetch('/api/auth/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ identifier: identifier.trim() }),
        });

        const seconds = retryAfterSeconds(response);
        if (response.status === 429 && seconds) {
            wait.start(seconds, waitKey(identifier));
            return;
        }

        if (!response.ok) {
            // 422 is the request validation, which carries no code. A 429
            // without a code comes from nginx's own rate limit.
            error =
                response.status === 422
                    ? field === 'tel'
                        ? m.auth_invalidPhone()
                        : m.auth_invalidEmail()
                    : await readApiError(
                          response,
                          response.status === 429
                              ? m.auth_tooManyRequests
                              : m.auth_failedToSendCode,
                      );
            return;
        }

        const data = await response.json();
        rememberField();
        sessionStorage.setItem('login_identifier', identifier.trim());
        sessionStorage.setItem(
            'login_retry_until',
            String(Date.now() + data.retry_after * 1000),
        );
        goto('/verify');
    } catch {
        error = m.common_connectionError();
    } finally {
        submitting = false;
    }
}
</script>

<div class="space-y-6">
	<!-- novalidate: a refused email shows under the field, as a phone number
	     does, rather than in the browser's bubble. -->
	<form onsubmit={handleSubmit} novalidate class="space-y-4">
		<div class="space-y-1.5">
			<label class="label">
				<span class="field-label">{field === 'tel' ? m.auth_phone() : m.auth_email()}</span>
				<!-- svelte-ignore a11y_autofocus -->
				<input
					bind:this={input}
					type={field}
					autocomplete={field}
					bind:value={identifier}
					oninput={handleInput}
					required
					autofocus
					enterkeyhint="send"
					class="input text-lg py-3 {field === 'tel' ? 'tabular-nums' : ''}"
					aria-invalid={!!error && !waiting}
					aria-describedby={error || waiting ? 'login-error' : 'login-hint'}
				/>
			</label>

			<!-- An error takes the place of the hint, as in a Material text field.
			     Two lines are kept for them: each hint takes two on a phone, and the
			     screen is centered, so a shorter text would move everything. -->
			<div class="min-h-10">
				{#if waiting}
					<WaitNotice id="login-error" remaining={wait.remaining} />
				{:else if error}
					<p id="login-error" class="flex items-start gap-1.5 text-error-600-400 text-sm" role="alert">
						<CircleAlert size={16} aria-hidden="true" class="shrink-0 mt-0.5" />
						<span>{error}</span>
					</p>
				{:else}
					<p id="login-hint" class="text-sm text-surface-600-400">{hint}</p>
				{/if}
			</div>
		</div>

		<button
			type="submit"
			disabled={submitting || waiting}
			class="btn preset-filled-primary-500 w-full text-lg py-3"
		>
			{submitting ? m.auth_sending() : m.auth_getCode()}
		</button>

		{#if configState.smsEnabled}
			<div class="flex justify-center">
				<button type="button" onclick={switchField} class="btn text-sm text-primary-800-200 hover:underline">
					{field === 'tel' ? m.auth_useEmail() : m.auth_usePhone()}
				</button>
			</div>
		{/if}
	</form>
</div>
