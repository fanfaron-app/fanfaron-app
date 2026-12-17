import { derived, get } from 'svelte/store';
import {
    apiUrl,
    DEADLINE_DEFAULT,
    handleResponseSignals,
    isGatewayFailure,
    withDeadline,
} from '#lib/api.ts';
import { onAppResume } from '#lib/capacitor-app.ts';
import {
    connected,
    connectivityEpoch,
    reachable,
    setProbeNow,
    setReachable,
} from '#lib/stores/network.ts';

/**
 * Asks the server whether it answers again, while the app believes it does not.
 *
 * A failed request marks the server unreachable. Only this probe clears that
 * while it runs: another response asks it to check at once (reportAnswered).
 * When the OS still reports a network, no `online` event comes. A page with
 * nothing in flight sends no request either. So the app stayed offline, with
 * its write actions turned off, until the user left the page. This probe sends
 * the missing request.
 *
 * A network that the OS reports lost is left to the `online` event. Each delay
 * is drawn at random below a ceiling that doubles after each failure ("full
 * jitter"). This keeps every client from hitting a server at the same moment
 * when it comes back from a deploy.
 */

/** Not `/api/health`: the backend keeps that one out of maintenance mode, and
 * a server in maintenance must answer the probe with its maintenance 503. */
export const PROBE_PATH = '/api/config';
/** As long as any request: on a slow network, a probe that gives up sooner
 *  would keep the app offline while the screens load (see reportAnswered). */
export const PROBE_TIMEOUT_MS = DEADLINE_DEFAULT;
export const PROBE_BASE_DELAY_MS = 2_000;
export const PROBE_MAX_DELAY_MS = 30_000;
/** How long the server has to stay up before the backoff starts over, and the
 * shortest gap between two recoveries. Both stop a flapping server from making
 * the app reload in a loop, as it did in August with every response. */
export const RECOVERY_COOLDOWN_MS = 30_000;

/** True while the OS reports a network but the server does not answer. */
const probeNeeded = derived(
    [connected, reachable],
    ([$connected, $reachable]) => $connected && !$reachable,
);

/** The longest wait before the next probe, after `failures` failed ones. */
export function probeCeiling(failures: number): number {
    return Math.min(PROBE_MAX_DELAY_MS, PROBE_BASE_DELAY_MS * 2 ** failures);
}

export interface ProbeOptions {
    /** Called when the probe finds the server again, at most once per
     * cooldown. Pages may have been drawn from the offline cache meanwhile. */
    onRecovery?: () => void;
}

/** Start probing whenever the server is unreachable; returns a stop function. */
export function startReachabilityProbe({
    onRecovery,
}: ProbeOptions = {}): () => void {
    let failures = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let deferredRecovery: ReturnType<typeof setTimeout> | undefined;
    let inFlight = false;
    /** Asked to probe at once while a probe was in flight. */
    let probeAgain = false;
    let lastRecoveryAt = -Infinity;
    let upSince = -Infinity;

    /** Drop the pending probe, if any. */
    const cancel = () => {
        clearTimeout(timer);
        timer = undefined;
    };

    /** Plan the next probe after a random delay below the current ceiling. */
    const schedule = () => {
        cancel();
        if (!get(probeNeeded)) return;
        timer = setTimeout(probe, Math.random() * probeCeiling(failures));
    };

    /** Report a recovery now, or at the end of the cooldown if one just ran. */
    const recover = () => {
        if (!onRecovery || deferredRecovery !== undefined) return;
        const wait = lastRecoveryAt + RECOVERY_COOLDOWN_MS - performance.now();
        if (wait > 0) {
            deferredRecovery = setTimeout(() => {
                deferredRecovery = undefined;
                // Down again meanwhile: the next probe that succeeds reports it.
                if (!get(probeNeeded)) recover();
            }, wait);
            return;
        }
        lastRecoveryAt = performance.now();
        onRecovery();
    };

    /** Send one probe. Only an answer from the app itself counts. */
    const probe = async () => {
        timer = undefined;
        if (!get(probeNeeded) || inFlight) return;
        // A hidden page does not probe, but keeps its turn: a resume event is
        // not sure to come, on a route that never registered for it.
        if (document.visibilityState === 'hidden') {
            schedule();
            return;
        }
        inFlight = true;
        const sentEpoch = connectivityEpoch();
        try {
            const response = await fetch(apiUrl(PROBE_PATH), {
                cache: 'no-store',
                credentials: 'include',
                signal: withDeadline(PROBE_TIMEOUT_MS),
            });
            if (response.headers.get('X-Maintenance')) {
                // Shows the maintenance screen, which takes over from here.
                setReachable(true);
                handleResponseSignals(
                    response.status,
                    response.headers,
                    sentEpoch,
                );
                return;
            }
            if (isGatewayFailure(response.status, response.headers)) {
                // A proxy answering for a backend that is not up yet. Any
                // other answer, even a refusal, comes from the app itself.
                throw new Error(`Probe answered ${response.status}`);
            }
            // The up time starts on the probe's own success only. Other ways
            // out of this state are guesses, such as the OS reporting a network
            // back, which also resets the flag.
            upSince = performance.now();
            setReachable(true);
            handleResponseSignals(response.status, response.headers, sentEpoch);
            // A response to a request sent before the OS reported a loss says
            // nothing about now. Reloading on it is the August loop.
            if (sentEpoch === connectivityEpoch()) recover();
        } catch {
            failures++;
            // A response came meanwhile: the server may be back.
            if (probeAgain) timer = setTimeout(probe, 0);
            else schedule();
        } finally {
            inFlight = false;
            probeAgain = false;
        }
    };

    const unsubscribe = probeNeeded.subscribe((needed) => {
        if (!needed) {
            cancel();
            return;
        }
        // A server that drops again soon after coming back keeps the delay it
        // had reached, instead of being probed every couple of seconds.
        if (performance.now() - upSince >= RECOVERY_COOLDOWN_MS) failures = 0;
        if (timer === undefined && !inFlight) schedule();
    });

    /** Probe at once, when the server is believed unreachable. */
    const probeAtOnce = () => {
        if (!get(probeNeeded)) return;
        if (inFlight) {
            probeAgain = true;
            return;
        }
        cancel();
        void probe();
    };

    // Coming back to the app is when the user wants an answer: probe at once.
    const stopResume = onAppResume(probeAtOnce);
    // So does a response from the server, which only the probe may turn into
    // a recovery: see reportAnswered.
    const stopProbeNow = setProbeNow(probeAtOnce);

    return () => {
        cancel();
        clearTimeout(deferredRecovery);
        unsubscribe();
        stopResume();
        stopProbeNow();
    };
}
