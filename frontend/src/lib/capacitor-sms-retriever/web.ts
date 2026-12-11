import { WebPlugin } from '@capacitor/core';

import type {
    AppSignatureResponse,
    SmsReceivedResponse,
    SmsRetrieverPlugin,
} from './definitions';

/**
 * Web implementation - SMS Retriever is not available on web.
 * On web, use autocomplete="one-time-code" on input fields instead.
 */
export class SmsRetrieverWeb extends WebPlugin implements SmsRetrieverPlugin {
    async startListening(): Promise<SmsReceivedResponse> {
        throw this.unavailable('SMS Retriever is only available on Android');
    }

    async stopListening(): Promise<void> {
        throw this.unavailable('SMS Retriever is only available on Android');
    }

    async getAppSignature(): Promise<AppSignatureResponse> {
        throw this.unavailable('SMS Retriever is only available on Android');
    }
}
