/** A wait that counts down to zero, read reactively from `remaining`.
 *
 * Reckoned against the clock rather than by counting ticks: a tab in the
 * background has its timers slowed, and a count of ticks would then fall
 * behind the server's own deadline. */
export class Countdown {
    remaining = $state(0);
    #key = $state('');
    #until = 0;
    #timer: ReturnType<typeof setInterval> | undefined;

    /** Count down from now until `seconds` have passed, for what `key` names:
     *  the identifier a refusal was about, or nothing when it holds for all. */
    start(seconds: number, key = ''): void {
        this.stop();
        if (!(seconds > 0)) return;
        this.#key = key;
        this.#until = Date.now() + seconds * 1000;
        this.#tick();
        this.#timer = setInterval(() => this.#tick(), 1000);
    }

    /** Whether a wait is still running for this key. */
    holds(key = ''): boolean {
        return this.remaining > 0 && this.#key === key;
    }

    /** Stop counting and drop whatever was left. */
    stop(): void {
        clearInterval(this.#timer);
        this.#timer = undefined;
        this.remaining = 0;
    }

    /** Bring `remaining` in line with the clock, stopping at zero. */
    #tick(): void {
        this.remaining = Math.max(
            0,
            Math.ceil((this.#until - Date.now()) / 1000),
        );
        if (this.remaining === 0) {
            clearInterval(this.#timer);
            this.#timer = undefined;
        }
    }
}

/** What a wait on an identifier is keyed by: the same address or number
 *  retyped with other spacing or case is still the same one. */
export function waitKey(identifier: string): string {
    return identifier.toLowerCase().replace(/[\s.()-]/g, '');
}

/** A wait the way people say it: "45 s", "4 min 32 s", "15 min".
 *  No-break spaces, so a number never ends a line apart from its unit. */
export function formatWait(seconds: number): string {
    const minutes = Math.floor(seconds / 60);
    const rest = seconds % 60;
    if (minutes === 0) return `${rest} s`;
    if (rest === 0) return `${minutes} min`;
    return `${minutes} min ${rest} s`;
}

/** How long a refused request says to wait, from its `Retry-After` header, or
 *  0 when it does not say. nginx's own rate limit answers without one. */
export function retryAfterSeconds(response: Response): number {
    const seconds = Number(response.headers.get('Retry-After'));
    return Number.isFinite(seconds) && seconds > 0 ? Math.ceil(seconds) : 0;
}
