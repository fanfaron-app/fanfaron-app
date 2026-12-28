import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    PROBE_MAX_DELAY_MS,
    probeCeiling,
    RECOVERY_COOLDOWN_MS,
    startReachabilityProbe,
} from './reachability';
import {
    offline,
    reachable,
    reportAnswered,
    setConnected,
    setReachable,
} from './stores/network';

const resumeHandlers = new Set<() => void>();

vi.mock('#lib/capacitor-app.ts', () => ({
    onAppResume: (handler: () => void) => {
        resumeHandlers.add(handler);
        return () => resumeHandlers.delete(handler);
    },
}));

vi.mock('#lib/api.ts', async (importOriginal) => {
    const network = await import('./stores/network');
    const { isGatewayFailure } =
        await importOriginal<typeof import('#lib/api.ts')>();
    return {
        apiUrl: (path: string) => `https://api.test${path}`,
        DEADLINE_DEFAULT: 15_000,
        isGatewayFailure,
        withDeadline: () => new AbortController().signal,
        // The real one does more, but this is the part the probe relies on.
        handleResponseSignals: () => network.reportAnswered(),
    };
});

const fetchMock = vi.fn();
const onRecovery = vi.fn();
let stop: () => void;

beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', fetchMock);
    vi.stubGlobal('document', { visibilityState: 'visible' });
    // The longest delay each time, so the test knows when the probe fires.
    vi.spyOn(Math, 'random').mockReturnValue(1);
    resumeHandlers.clear();
    setConnected(false);
    setConnected(true);
    stop = startReachabilityProbe({ onRecovery });
});

afterEach(() => {
    stop();
    vi.useRealTimers();
    vi.unstubAllGlobals();
});

describe('probeCeiling', () => {
    it('doubles after each failure, up to a cap', () => {
        expect(probeCeiling(0)).toBe(2_000);
        expect(probeCeiling(1)).toBe(4_000);
        expect(probeCeiling(2)).toBe(8_000);
        expect(probeCeiling(10)).toBe(PROBE_MAX_DELAY_MS);
    });
});

describe('startReachabilityProbe', () => {
    it('sends nothing while the server answers', async () => {
        await vi.advanceTimersByTimeAsync(60_000);
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('brings the app back online once the server answers again', async () => {
        fetchMock.mockResolvedValue(new Response(null, { status: 200 }));
        setReachable(false);
        expect(get(offline)).toBe(true);

        await vi.advanceTimersByTimeAsync(2_000);

        expect(fetchMock).toHaveBeenCalledOnce();
        expect(fetchMock.mock.calls[0][0]).toBe('https://api.test/api/config');
        expect(get(reachable)).toBe(true);
        expect(get(offline)).toBe(false);
        // Nothing more once it is back.
        await vi.advanceTimersByTimeAsync(60_000);
        expect(fetchMock).toHaveBeenCalledOnce();
    });

    it('counts a refusal from the app itself as an answer', async () => {
        // nginx limiting the rate: the server is there.
        fetchMock.mockResolvedValue(
            new Response('<html>429</html>', {
                status: 429,
                headers: { 'content-type': 'text/html' },
            }),
        );
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);
        expect(get(reachable)).toBe(true);
    });

    it('does not count a proxy answering for a backend that is down', async () => {
        fetchMock.mockResolvedValue(new Response(null, { status: 502 }));
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);
        expect(get(reachable)).toBe(false);
        expect(onRecovery).not.toHaveBeenCalled();
        // And keeps probing.
        await vi.advanceTimersByTimeAsync(4_000);
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    it('waits longer after each failure', async () => {
        fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
        setReachable(false);

        await vi.advanceTimersByTimeAsync(2_000);
        expect(fetchMock).toHaveBeenCalledTimes(1);
        await vi.advanceTimersByTimeAsync(3_999);
        expect(fetchMock).toHaveBeenCalledTimes(1);
        await vi.advanceTimersByTimeAsync(1);
        expect(fetchMock).toHaveBeenCalledTimes(2);
        await vi.advanceTimersByTimeAsync(8_000);
        expect(fetchMock).toHaveBeenCalledTimes(3);
        expect(get(offline)).toBe(true);
    });

    it('leaves a network the OS reports lost to the online event', async () => {
        setReachable(false);
        setConnected(false);
        await vi.advanceTimersByTimeAsync(60_000);
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('waits for a hidden app to come back, then probes at once', async () => {
        fetchMock.mockResolvedValue(new Response(null, { status: 200 }));
        vi.stubGlobal('document', { visibilityState: 'hidden' });
        setReachable(false);
        await vi.advanceTimersByTimeAsync(60_000);
        expect(fetchMock).not.toHaveBeenCalled();

        vi.stubGlobal('document', { visibilityState: 'visible' });
        for (const handler of resumeHandlers) handler();
        await vi.advanceTimersByTimeAsync(0);

        expect(fetchMock).toHaveBeenCalledOnce();
        expect(get(offline)).toBe(false);
    });

    it('keeps its turn while hidden, without waiting for a resume event', async () => {
        fetchMock.mockResolvedValue(new Response(null, { status: 200 }));
        vi.stubGlobal('document', { visibilityState: 'hidden' });
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);
        expect(fetchMock).not.toHaveBeenCalled();

        vi.stubGlobal('document', { visibilityState: 'visible' });
        await vi.advanceTimersByTimeAsync(2_000);

        expect(fetchMock).toHaveBeenCalledOnce();
        expect(get(offline)).toBe(false);
    });

    it('stops for good once stopped', async () => {
        fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
        stop();
        setReachable(false);
        await vi.advanceTimersByTimeAsync(60_000);
        expect(fetchMock).not.toHaveBeenCalled();
    });
});

describe('a response while the server is believed unreachable', () => {
    it('makes the probe check at once, which reloads the pages', async () => {
        // A retry that lands once the server is back: the pages read during
        // the outage still get their reload.
        fetchMock.mockResolvedValue(new Response(null, { status: 200 }));
        setReachable(false);
        reportAnswered();
        expect(get(reachable)).toBe(false);
        await vi.advanceTimersByTimeAsync(0);
        expect(fetchMock).toHaveBeenCalledOnce();
        expect(get(reachable)).toBe(true);
        expect(onRecovery).toHaveBeenCalledOnce();
    });

    it('probes again at once when it came during a probe that failed', async () => {
        // The probe waits on a server that is down, which comes back meanwhile.
        let fail: (reason: Error) => void = () => {};
        fetchMock.mockImplementationOnce(
            () =>
                new Promise((_, reject) => {
                    fail = reject;
                }),
        );
        fetchMock.mockResolvedValue(new Response(null, { status: 200 }));
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);
        expect(fetchMock).toHaveBeenCalledOnce();
        reportAnswered();
        fail(new Error('Deadline'));
        await vi.advanceTimersByTimeAsync(0);
        expect(fetchMock).toHaveBeenCalledTimes(2);
        expect(get(reachable)).toBe(true);
        expect(onRecovery).toHaveBeenCalledOnce();
    });

    it('ends the outage itself when no probe runs', () => {
        stop();
        setReachable(false);
        reportAnswered();
        expect(get(reachable)).toBe(true);
    });

    it('waits for the online event when the OS reports no network', async () => {
        setConnected(false);
        setReachable(false);
        reportAnswered();
        await vi.advanceTimersByTimeAsync(PROBE_MAX_DELAY_MS);
        expect(fetchMock).not.toHaveBeenCalled();
        expect(get(reachable)).toBe(false);
    });
});

describe('onRecovery', () => {
    const ok = () => new Response(null, { status: 200 });

    it('is called when the probe finds the server, not on other responses', async () => {
        setReachable(false);
        setReachable(true);
        expect(onRecovery).not.toHaveBeenCalled();

        fetchMock.mockResolvedValue(ok());
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);
        expect(onRecovery).toHaveBeenCalledOnce();
    });

    it('defers a recovery inside the cooldown instead of dropping it', async () => {
        fetchMock.mockImplementation(async () => ok());
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);
        expect(onRecovery).toHaveBeenCalledTimes(1);

        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);
        expect(get(offline)).toBe(false);
        expect(onRecovery).toHaveBeenCalledTimes(1);

        await vi.advanceTimersByTimeAsync(RECOVERY_COOLDOWN_MS);
        expect(onRecovery).toHaveBeenCalledTimes(2);
    });

    it('drops a deferred recovery if the server is down again', async () => {
        fetchMock.mockImplementation(async () => ok());
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);

        fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
        setReachable(false);
        // Past the end of the cooldown, when the deferred recovery fires.
        await vi.advanceTimersByTimeAsync(RECOVERY_COOLDOWN_MS);
        expect(get(offline)).toBe(true);
        expect(onRecovery).toHaveBeenCalledTimes(1);
    });

    it('ignores a response to a probe sent before the OS reported a loss', async () => {
        let answer: (r: Response) => void = () => {};
        fetchMock.mockReturnValue(
            new Promise<Response>((resolve) => {
                answer = resolve;
            }),
        );
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);
        setConnected(false);
        answer(ok());
        await vi.advanceTimersByTimeAsync(0);
        expect(onRecovery).not.toHaveBeenCalled();
    });

    it('keeps the backoff for a server that drops again soon after', async () => {
        fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000 + 4_000);
        expect(fetchMock).toHaveBeenCalledTimes(2);

        fetchMock.mockImplementation(async () => ok());
        await vi.advanceTimersByTimeAsync(8_000);
        expect(get(offline)).toBe(false);

        // Down again at once: the next probe waits the ceiling it had reached.
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);
        expect(fetchMock).toHaveBeenCalledTimes(3);
        await vi.advanceTimersByTimeAsync(6_000);
        expect(fetchMock).toHaveBeenCalledTimes(4);
    });

    it('starts the backoff over after an OS loss, not keeping it', async () => {
        fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000 + 4_000 + 8_000);
        expect(fetchMock).toHaveBeenCalledTimes(3);

        // The OS drops the link and brings it back; the server never answered.
        setConnected(false);
        setConnected(true);
        setReachable(false);
        await vi.advanceTimersByTimeAsync(2_000);
        expect(fetchMock).toHaveBeenCalledTimes(4);
    });
});
