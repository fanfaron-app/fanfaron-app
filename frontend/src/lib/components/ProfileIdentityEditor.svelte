<script lang="ts">
import { Trash2 } from '@lucide/svelte';
import { onMount, tick } from 'svelte';
import { apiFetch } from '#lib/api.ts';
import { closeOnBack } from '#lib/close-on-back.svelte.ts';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import WaitNotice from '#lib/components/WaitNotice.svelte';
import { readApiError } from '#lib/errors.ts';
import { escapeHtml } from '#lib/html.ts';
import { blockedOffline, offlineGuard } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { examplePhone, formatPhone } from '#lib/phone.ts';
import { startSmsOtpListener, stopSmsOtpListener } from '#lib/sms.ts';
import { auth, currentUser } from '#lib/stores/auth.ts';
import { configState, loadConfig } from '#lib/stores/config.svelte.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import {
    Countdown,
    formatWait,
    retryAfterSeconds,
    waitKey,
} from '#lib/wait.svelte.ts';

interface Props {
    type: 'email' | 'phone';
}

let { type }: Props = $props();

let step: 'input' | 'otp' = $state('input');
let identifier = $state('');
let code = $state('');
let submitting = $state(false);
let error = $state('');

// A refusal that says how long to wait holds the button until then, for the
// identifier it was given for.
const wait = new Countdown();
const waiting = $derived(wait.holds(waitKey(identifier)));
// Until the code may be sent again. After a sent code it only holds the
// button; after a refusal it also says why.
const resendWait = new Countdown();
let resendRefused = $state(false);
let resending = $state(false);
let resent = $state(false);
const refusedWait = $derived(resendRefused ? resendWait.remaining : 0);
$effect(() => () => {
    wait.stop();
    resendWait.stop();
});
let mergeWarning: { type: string; value: string } | null = $state(null);
let formRef: HTMLFormElement | undefined = $state();
let confirmDeleteOpen = $state(false);

const currentValue = $derived(
    type === 'email'
        ? ($currentUser?.email ?? null)
        : ($currentUser?.phone ?? null),
);

// An identity can only be removed while a second one remains to log in with.
const canRemove = $derived(!!($currentUser?.email && $currentUser?.phone));

const phonePlaceholder = $derived(
    examplePhone(configState.defaultPhoneCountry),
);

const title = $derived(
    type === 'email'
        ? currentValue
            ? m.identity_changeEmail()
            : m.identity_addEmail()
        : currentValue
          ? m.identity_changePhone()
          : m.identity_addPhone(),
);

const headerActions = $derived<HeaderAction[]>(
    canRemove
        ? [
              {
                  icon: Trash2,
                  label:
                      type === 'email'
                          ? m.profile_removeEmail()
                          : m.profile_removePhone(),
                  onclick: () => {
                      confirmDeleteOpen = true;
                  },
                  primary: true,
              },
          ]
        : [],
);

onMount(() => {
    void loadConfig();
    return () => stopSmsOtpListener();
});

// Back, from the header, the edge of the screen or the phone, goes from the
// code to the address or number, which can then be corrected.
closeOnBack(() => step === 'otp', cancelOtp);

/** Fill in and send the code as soon as its SMS arrives. */
function listenForCode() {
    if (type !== 'phone') return;
    startSmsOtpListener(async (receivedCode) => {
        // Already sent by hand: sending it again would spend a used code.
        if (submitting) return;
        code = receivedCode;
        await tick();
        formRef?.requestSubmit();
    });
}

/** Send a code to the address or number typed in, then ask for it. */
async function requestOtp() {
    if (blockedOffline()) return;
    error = '';
    submitting = true;
    mergeWarning = null;

    try {
        const response = await apiFetch('/api/auth/profile/identity', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ identifier: identifier.trim() }),
        });

        if (response.ok) {
            const data = await response.json();
            step = 'otp';
            code = '';
            resendWait.start(data.retry_after);
            listenForCode();
        } else {
            const seconds = retryAfterSeconds(response);
            if (response.status === 429 && seconds) {
                wait.start(seconds, waitKey(identifier));
            } else {
                error = await readApiError(
                    response,
                    m.profile_failedToSendCode,
                );
            }
        }
    } catch {
        error = m.common_connectionError();
    } finally {
        submitting = false;
    }
}

/** Check the code and save the address or number. `force` confirms a merge
 *  with the account that already has it. */
async function verify(force = false) {
    if (blockedOffline()) return;
    error = '';
    resent = false;
    // The refused resend still holds its button, but the notice gives way to
    // what the check says.
    resendRefused = false;
    submitting = true;

    try {
        const response = await apiFetch('/api/auth/profile/identity/verify', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                identifier: identifier.trim(),
                code: code.trim(),
                force,
            }),
        });

        if (response.status === 409) {
            const data = await response.json();
            mergeWarning = data.lost_identity;
            submitting = false;
            return;
        }

        if (response.ok) {
            await auth.check(true);
            // Stay on the pane: reset to the input step so the refreshed current
            // value shows and the rail updates, without leaving the section.
            cancelOtp();
            identifier = '';
        } else {
            // 409 and 200 are handled above. A 400 is a bad or expired code,
            // a 403 an identity of a suspended account. Anything else (a lost
            // session, a server fault) has no better wording than the generic one.
            if (response.status === 403) {
                error = await readApiError(
                    response,
                    m.profile_verificationFailed,
                );
                return;
            }
            error =
                response.status === 400
                    ? m.verify_invalidCode()
                    : m.profile_verificationFailed();
        }
    } catch {
        error = m.common_connectionError();
    } finally {
        submitting = false;
    }
}

/** Send the code again, to the same address or number. */
async function resend() {
    if (blockedOffline()) return;
    resending = true;
    error = '';
    resent = false;

    try {
        const response = await apiFetch('/api/auth/profile/identity', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ identifier: identifier.trim() }),
        });

        if (response.ok) {
            const data = await response.json();
            resent = true;
            resendRefused = false;
            resendWait.start(data.retry_after);
            listenForCode();
        } else {
            const seconds = retryAfterSeconds(response);
            if (response.status === 429 && seconds) {
                resendWait.start(seconds);
                resendRefused = true;
            } else {
                error = await readApiError(
                    response,
                    m.profile_failedToSendCode,
                );
            }
        }
    } catch {
        error = m.common_connectionError();
    } finally {
        resending = false;
    }
}

/** Go back from the code to the address or number, kept for correction. */
function cancelOtp() {
    step = 'input';
    code = '';
    error = '';
    mergeWarning = null;
    resent = false;
    resendRefused = false;
    resendWait.stop();
    stopSmsOtpListener();
}

/** Remove the address or number, and stay on the pane to add another.
 *  Resolves to why it failed, for the dialog. */
async function deleteIdentity(): Promise<string | undefined> {
    if (blockedOffline()) return;
    try {
        const response = await apiFetch('/api/auth/profile/identity', {
            method: 'DELETE',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ type }),
        });
        if (!response.ok) {
            return await readApiError(response, m.profile_failedToRemove);
        }
        await auth.check(true);
    } catch {
        return m.common_connectionError();
    }
    // Stay on the pane, as after a change: it now offers to add one.
    cancelOtp();
    identifier = '';
}
</script>

<PageHeader
	{title}
	actions={headerActions}
	backHref="/settings/contact"
	onBack={step === 'otp' ? cancelOtp : null}
/>

<section class="space-y-6">
	{#if step === 'input'}
		<!-- What there is now, and how a new one is confirmed, read before the field. -->
		<p id="identity-hint" class="text-sm text-surface-600-400">
			{#if currentValue}
				{@html type === 'email'
					? m.identity_currentEmail({ value: currentValue })
					: m.identity_currentPhone({
							// Kept on one line.
							value: formatPhone(currentValue).replaceAll(' ', '\u00a0'),
						})}
			{/if}
			{type === 'email' ? m.identity_codeHintEmail() : m.identity_codeHintSms()}
		</p>

		<form onsubmit={(e) => { e.preventDefault(); requestOtp(); }} class="space-y-4">
			<label class="label">
				<span class="field-label">
					{type === 'email' ? m.identity_enterNewEmail() : m.identity_enterNewPhone()}
				</span>
				<!-- svelte-ignore a11y_autofocus -->
				<input
					type={type === 'email' ? 'email' : 'tel'}
					class="input"
					bind:value={identifier}
					placeholder={type === 'email' ? 'email@example.com' : phonePlaceholder}
					required
					autofocus
					disabled={submitting}
					aria-invalid={!!error && !waiting}
					aria-describedby={error || waiting ? 'identity-error' : 'identity-hint'}
				/>
			</label>

			{#if waiting}
				<WaitNotice id="identity-error" remaining={wait.remaining} />
			{:else if error}
				<p id="identity-error" class="text-error-600-400 text-sm" role="alert">{error}</p>
			{/if}

			<button
				use:offlineGuard
				type="submit"
				class="btn preset-filled-primary-500 w-full"
				disabled={submitting || waiting || !identifier.trim()}
			>
				{submitting ? m.identity_sending() : m.identity_sendCode()}
			</button>
		</form>
	{:else}
		<form bind:this={formRef} onsubmit={(e) => { e.preventDefault(); verify(); }} class="space-y-4">
			<p class="text-sm text-surface-600-400 break-words">
				{@html m.profile_codeSentTo({ identifier: escapeHtml(identifier.trim()) })}
			</p>

			<label class="label">
				<span class="field-label">{m.profile_verificationCode()}</span>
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
					disabled={submitting}
					aria-invalid={!!error}
					aria-describedby={error || refusedWait ? 'identity-error' : undefined}
				/>
			</label>

			{#if mergeWarning}
				<div class="card preset-filled-warning-500 p-3 text-sm space-y-2">
					<p>{(mergeWarning.type === 'phone' ? m.profile_mergeWarningPhone : m.profile_mergeWarningEmail)({ value: mergeWarning.value })}</p>
					<button
						type="button"
						class="btn btn-sm preset-filled-error-500"
						disabled={submitting}
						onclick={() => verify(true)}
					>
						{m.profile_confirmMerge()}
					</button>
				</div>
			{/if}

			{#if refusedWait}
				<WaitNotice id="identity-error" remaining={refusedWait} />
			{:else if error}
				<p id="identity-error" class="text-error-600-400 text-sm" role="alert">{error}</p>
			{/if}

			<button
				use:offlineGuard
				type="submit"
				class="btn preset-filled-primary-500 w-full"
				disabled={submitting || code.length !== 6}
			>
				{submitting ? m.profile_verifying() : m.profile_verify()}
			</button>

			<!-- No code: send it again, or fix the address or number it went to. -->
			<div class="space-y-2 border-t border-surface-200-800 pt-6">
				<p class="text-sm text-surface-600-400">{m.verify_didntReceive()}</p>
				<button
					use:offlineGuard
					type="button"
					class="btn preset-tonal w-full"
					onclick={resend}
					disabled={submitting || resending || resendWait.remaining > 0}
				>
					{#if resending}
						{m.identity_sending()}
					{:else if resendWait.remaining > 0}
						{m.verify_resendIn({ wait: formatWait(resendWait.remaining) })}
					{:else}
						{m.verify_resend()}
					{/if}
				</button>
				<button type="button" class="btn preset-tonal w-full" onclick={cancelOtp} disabled={submitting}>
					{type === 'email' ? m.identity_editEmail() : m.identity_editPhone()}
				</button>
				<div aria-live="polite">
					{#if resent}
						<p class="text-success-600-400 text-sm">{m.verify_codeResent()}</p>
					{/if}
				</div>
			</div>
		</form>
	{/if}
</section>

<ConfirmDialog
	bind:open={confirmDeleteOpen}
	description={type === 'email' ? m.identity_removeEmailConfirm() : m.identity_removePhoneConfirm()}
	confirmLabel={m.common_remove()}
	onConfirm={deleteIdentity}
/>
