import {
    Capacitor,
    type CapacitorException,
    ExceptionCode,
} from '@capacitor/core';
import { SmsRetriever } from '#lib/capacitor-sms-retriever/index.ts';

/**
 * Extract OTP code from SMS message.
 * Looks for a 6-digit number in the message.
 */
function extractOtpFromMessage(message: string): string | null {
    const match = message.match(/\b(\d{6})\b/);
    return match ? match[1] : null;
}

/** The one WebOTP request waiting for an SMS, so that stopping can cancel it. */
let webOtpRequest: AbortController | undefined;

/**
 * Let the browser read the code from the SMS, through the WebOTP API.
 *
 * Chrome on Android shows the code it received and asks before sharing it.
 * Chrome on a computer gets it from a phone signed in to the same account.
 * Safari has no such API: its keyboard offers the code instead.
 */
async function listenWithWebOtp(
    onCodeReceived: (code: string) => void,
): Promise<void> {
    if (!('OTPCredential' in globalThis)) return;

    webOtpRequest?.abort();
    const request = new AbortController();
    webOtpRequest = request;
    try {
        // `otp` is missing from TypeScript's DOM types.
        const credential = (await navigator.credentials.get({
            otp: { transport: ['sms'] },
            signal: request.signal,
        } as CredentialRequestOptions)) as { code?: string } | null;
        // Stopped while the code was on its way: the page has moved on.
        if (credential?.code && !request.signal.aborted) {
            onCodeReceived(credential.code);
        }
    } catch {
        // Cancelled, declined or no SMS: the code gets typed by hand.
    } finally {
        if (webOtpRequest === request) webOtpRequest = undefined;
    }
}

/**
 * Start listening for the SMS that carries the login code, and call
 * `onCodeReceived` with the code once it arrives.
 *
 * The Android app reads it with SMS Retriever, a browser with WebOTP.
 */
export async function startSmsOtpListener(
    onCodeReceived: (code: string) => void,
): Promise<void> {
    if (!Capacitor.isNativePlatform()) {
        return listenWithWebOtp(onCodeReceived);
    }
    if (Capacitor.getPlatform() !== 'android') {
        return;
    }

    try {
        // The plugin answers only the first call while it listens, so a second
        // start, after a code is sent again, would never hear back.
        await SmsRetriever.stopListening();
        const { message } = await SmsRetriever.startListening();
        const code = extractOtpFromMessage(message);
        if (code) {
            onCodeReceived(code);
        }
    } catch (error) {
        // A timeout is the normal ending: nothing arrived within five minutes, and
        // the user typed the code. UNIMPLEMENTED is not — it means the native class
        // never reached the APK, and that used to be indistinguishable from a
        // timeout, so the auto-fill was missing for months without a trace.
        if (
            (error as CapacitorException)?.code === ExceptionCode.Unimplemented
        ) {
            console.error(
                'SMS Retriever has no native implementation: check that MainActivity registers SmsRetrieverPlugin.',
                error,
            );
            return;
        }
        console.debug('SMS Retriever:', error);
    }
}

/**
 * Stop listening for SMS.
 */
export async function stopSmsOtpListener(): Promise<void> {
    webOtpRequest?.abort();
    if (
        !Capacitor.isNativePlatform() ||
        Capacitor.getPlatform() !== 'android'
    ) {
        return;
    }

    try {
        await SmsRetriever.stopListening();
    } catch {
        // Ignore errors
    }
}

/**
 * Get the app signature hash for SMS Retriever.
 * This hash must be included at the end of SMS messages.
 * Returns null on non-Android platforms.
 */
export async function getAppSignature(): Promise<string | null> {
    if (
        !Capacitor.isNativePlatform() ||
        Capacitor.getPlatform() !== 'android'
    ) {
        return null;
    }

    try {
        const { signature } = await SmsRetriever.getAppSignature();
        return signature;
    } catch {
        return null;
    }
}
