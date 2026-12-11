import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { startSmsOtpListener, stopSmsOtpListener } from '#lib/sms.ts';

describe('startSmsOtpListener in a browser', () => {
    const get = vi.fn();

    beforeEach(() => {
        vi.stubGlobal('OTPCredential', class {});
        vi.stubGlobal('navigator', { credentials: { get } });
    });

    afterEach(() => {
        vi.unstubAllGlobals();
        get.mockReset();
    });

    it('fills in the code the browser read from the SMS', async () => {
        get.mockResolvedValue({ code: '123456' });
        const received = vi.fn();

        await startSmsOtpListener(received);

        expect(get).toHaveBeenCalledWith(
            expect.objectContaining({ otp: { transport: ['sms'] } }),
        );
        expect(received).toHaveBeenCalledWith('123456');
    });

    it('cancels the request when the page stops listening', async () => {
        let signal: AbortSignal | undefined;
        get.mockImplementation((options: { signal: AbortSignal }) => {
            signal = options.signal;
            return new Promise((_, reject) =>
                signal?.addEventListener('abort', () => reject(signal?.reason)),
            );
        });
        const received = vi.fn();

        const listening = startSmsOtpListener(received);
        await stopSmsOtpListener();
        await listening;

        expect(signal?.aborted).toBe(true);
        expect(received).not.toHaveBeenCalled();
    });

    it('drops a code that arrives after the page stopped listening', async () => {
        get.mockResolvedValue({ code: '123456' });
        const received = vi.fn();

        const listening = startSmsOtpListener(received);
        await stopSmsOtpListener();
        await listening;

        expect(received).not.toHaveBeenCalled();
    });

    it('does nothing in a browser without WebOTP', async () => {
        vi.unstubAllGlobals();
        vi.stubGlobal('navigator', { credentials: { get } });

        await startSmsOtpListener(vi.fn());

        expect(get).not.toHaveBeenCalled();
    });
});
