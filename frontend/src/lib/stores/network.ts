import { derived, get, readonly, writable } from 'svelte/store';

/**
 * Connectivity as the system reports it: Capacitor's Network plugin on a
 * device, the `online`/`offline` window events on the web. Authoritative and
 * quiet — it changes when an interface changes, not when a request fails.
 */
const connectedState = writable(true);

export const connected = readonly(connectedState);

/**
 * Whether the backend answered the last request whose outcome we know. Inferred
 * rather than reported, and the only signal that catches "server down while the
 * device still says it is online", which no OS event ever mentions.
 */
const reachableState = writable(true);

export const reachable = readonly(reachableState);

/**
 * Whether the backend is currently unreachable, for either reason.
 *
 * The two signals above are kept apart on purpose. They used to be one flag both
 * of them wrote to, with equal authority, and a response to a request sent
 * *before* the network dropped would land afterwards and claim the server was
 * reachable again — true of the moment it was sent, false of the moment it
 * arrived. Every one of those false recoveries triggered a full
 * `refreshAll()`, whose own requests then failed, and any remaining response
 * restarted the cycle: six reloads of one route in 33 ms, measured, ending on
 * the offline error screen with a write action briefly clickable. Deriving the
 * flag means an inference can no longer contradict what the system just said.
 *
 * TanStack Query draws the same line — its `onlineManager` listens to the two
 * window events and never inspects a request's outcome — and `lib/query.ts`
 * feeds it from here.
 *
 * What an inference still cannot do is contradict a report made after it was
 * sent. What it can do, through `confirmConnected` below, is settle a report
 * that nothing else would ever revisit.
 */
export const offline = derived(
    [connectedState, reachableState],
    ([$connected, $reachable]) => !$connected || !$reachable,
);

/**
 * How many times connectivity has been reported lost. A request carries the
 * value it left with, so a response can be told apart from one that was already
 * in flight when the link dropped — the difference between a proof and a stale
 * claim, and what lets a response speak about the interface at all.
 */
let lossCount = 0;

/** The value a request must carry to be able to vouch for the interface. */
export function connectivityEpoch(): number {
    return lossCount;
}

/** Report what the OS says about the network. */
export function setConnected(value: boolean): void {
    if (get(connectedState) === value) return;
    if (!value) lossCount++;
    connectedState.set(value);
    // An interface coming back makes every earlier guess about the server stale,
    // so the inference resets instead of holding the app offline until some
    // request happens to succeed. It is also what makes the revalidation that
    // follows a reconnection able to run at all.
    if (value) reachableState.set(true);
}

/** Report whether the backend answered, from a request's outcome. */
export function setReachable(value: boolean): void {
    if (get(reachableState) !== value) reachableState.set(value);
}

/** Asks the reachability probe to check the server at once. Set by the probe
 *  while it runs. */
let probeNow: (() => void) | null = null;

/** Register the probe's check; returns a function that removes it. */
export function setProbeNow(check: () => void): () => void {
    probeNow = check;
    return () => {
        if (probeNow === check) probeNow = null;
    };
}

/**
 * Report that the server answered a request.
 *
 * While the server is believed unreachable, this asks the probe to check at
 * once, and leaves the outage to it. The probe reloads what was read during
 * the outage. A response here, such as a retry that lands once the server is
 * back, would end the outage without that reload. With no probe running, the
 * response ends the outage itself.
 */
export function reportAnswered(): void {
    if (get(reachableState)) return;
    if (probeNow) probeNow();
    else reachableState.set(true);
}

/**
 * A response vouching for the interface itself, not just for the server.
 *
 * Only a request that left *after* the last reported loss can do that, which is
 * what `sentEpoch` carries. Without that condition this would be the old bug
 * described above; with it, the one report nothing else can correct — a browser
 * that says it is offline at startup while every request succeeds, an interface
 * that never dropped and so never fires the `online` event that would clear the
 * flag — stops outliving the truth.
 */
export function confirmConnected(sentEpoch: number): void {
    if (sentEpoch !== lossCount) return;
    setConnected(true);
}

/**
 * Whether the backend is in maintenance mode. Set when any API call returns a
 * 503 carrying the X-Maintenance marker; the root layout then covers the app
 * with a maintenance screen until the user reloads.
 */
export const maintenance = writable(false);

/** Update the flag, skipping redundant notifications. */
export function setMaintenance(value: boolean): void {
    if (get(maintenance) !== value) maintenance.set(value);
}

/**
 * Whether the API no longer serves this version of the app. Set when any API
 * call returns a 426 carrying the X-Client-Outdated marker; the root layout
 * then covers the app with a screen that asks for an update.
 */
export const clientOutdated = writable(false);

/** Raise the flag. It stays up until the app reloads into a newer version. */
export function setClientOutdated(): void {
    if (!get(clientOutdated)) clientOutdated.set(true);
}
