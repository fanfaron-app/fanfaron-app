/**
 * Response from startListening when an SMS is received.
 */
export interface SmsReceivedResponse {
    /** Full SMS message body */
    message: string;
}

/**
 * Response from getAppSignature.
 */
export interface AppSignatureResponse {
    /** 11-character hash to include in SMS messages */
    signature: string;
}

/**
 * Capacitor SMS Retriever Plugin for Android.
 *
 * Uses the SMS Retriever API to automatically read OTP codes
 * without requiring SMS permissions.
 */
export interface SmsRetrieverPlugin {
    /**
     * Start listening for incoming SMS messages.
     * The SMS must contain the app's hash signature.
     * Listening times out after 5 minutes.
     *
     * @returns Promise that resolves when an SMS is received
     */
    startListening(): Promise<SmsReceivedResponse>;

    /**
     * Stop listening for SMS messages.
     */
    stopListening(): Promise<void>;

    /**
     * Get the app's signature hash for SMS Retriever.
     * This hash must be included at the end of the SMS message.
     *
     * Format: Your code is 123456\n\nFA+9qCX9VSu
     *
     * @returns Promise with the 11-character signature hash
     */
    getAppSignature(): Promise<AppSignatureResponse>;
}
