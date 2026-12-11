/**
 * Saving an edit page without a Save button.
 *
 * A text field saves when it is left, every other control when it changes.
 * The page sends only what differs from what the server has, field by field,
 * so a field that cannot be saved yet holds back nothing else, and a failure
 * shows under the fields it concerns. A save that goes through shows nothing.
 *
 * Saves run one at a time: what changes while one runs goes out in the next.
 * Leaving the page, or the app going to the background, saves what is still
 * pending first.
 */
import { untrack } from 'svelte';
import { get } from 'svelte/store';
import { readApiError } from '#lib/errors.ts';
import * as m from '#lib/paraglide/messages.js';
import { offline } from '#lib/stores/network.ts';
import { readOnlyBand } from '#lib/stores/readOnlyBand.ts';
import { beforeNavigate, goto } from '$app/navigation';

/** How long a save runs before its fields say so. */
export const SLOW_AFTER_MS = 1000;

/** Why the server did not save a batch. */
export interface Refusal {
    message: string;
    /** Whether sending the same again would be refused again: the server
     *  turned the request down. A server that failed or asked to slow down
     *  may take it on the next try. */
    final: boolean;
}

/** One save: the fields it carries, and how to send them. */
export interface SaveBatch {
    fields: string[];
    /** Send the fields. Resolves to why the server did not save them, or null
     *  once saved. Throws when the request did not go through. */
    run: () => Promise<Refusal | null>;
}

interface AutoSaverOptions {
    /** What can be sent now among the fields `include` accepts, or null when
     *  nothing can. */
    prepare: (include: (field: string) => boolean) => SaveBatch | null;
    /** The fields that differ from what the server has, in page order, each
     *  with its value as a string, to tell when it changes again. */
    pending: () => Record<string, string>;
}

/** Why a batch was not saved, and whether the server itself refused it. */
interface Failure {
    message: string;
    refused: boolean;
}

export class AutoSaver {
    /** Why each field could not be saved, kept until it is. */
    errors = $state<Record<string, string>>({});
    /** The fields in the save running now. */
    saving = $state<string[]>([]);
    /** Whether the running save has taken long enough to say so. */
    slow = $state(false);
    /** A navigation held back because something is not saved: the page asks
     *  whether to leave anyway. */
    blockedLeave = $state(false);

    #prepare: AutoSaverOptions['prepare'];
    #pending: AutoSaverOptions['pending'];
    /** The value of each field the server refused. Sending it again would
     *  only be refused again, and hold back what goes with it, so it waits
     *  until it changes or Retry is pressed. */
    #refused = new Map<string, string>();
    #queued = false;
    #running: Promise<void> | null = null;
    #leaving = false;
    /** Where a navigation held back for a save goes once it is done. */
    #waitingNavigation: (() => void) | null = null;
    #resume: (() => void) | null = null;

    /** Create it while the page initialises: it watches navigation. */
    constructor({ prepare, pending }: AutoSaverOptions) {
        this.#prepare = prepare;
        this.#pending = pending;

        beforeNavigate((nav) => {
            if (this.#leaving || !this.dirty) return;
            nav.cancel();
            // Closing the tab cannot wait for a save: the browser asks instead.
            if (nav.type === 'leave') return;
            const target = nav.to?.url;
            const resume =
                nav.type === 'popstate'
                    ? () => history.go(nav.delta ?? -1)
                    : () => {
                          if (!target) return;
                          // goto only follows links inside the app.
                          if (target.origin === location.origin) goto(target);
                          else location.href = target.href;
                      };
            // A second attempt while the save runs replaces the first: going
            // back twice must not go back two pages.
            const alreadyWaiting = this.#waitingNavigation !== null;
            this.#waitingNavigation = resume;
            if (alreadyWaiting) return;
            this.save().then(() => {
                const go = this.#waitingNavigation;
                this.#waitingNavigation = null;
                if (!go) return;
                if (this.dirty) {
                    this.#resume = go;
                    this.blockedLeave = true;
                    return;
                }
                this.#leaving = true;
                go();
            });
        });

        $effect(() => {
            // The system may stop an app in the background without a word, so
            // what is typed but not yet left goes out now.
            const onHide = () => {
                if (document.visibilityState === 'hidden' && this.dirty)
                    this.save();
            };
            document.addEventListener('visibilitychange', onHide);
            return () =>
                document.removeEventListener('visibilitychange', onHide);
        });

        // What could not go out while offline goes out once back online. Only
        // on that change: untracked, so reading the page's state in pending()
        // does not make this rerun on every keystroke.
        let wasOffline = get(offline);
        $effect(() =>
            untrack(() =>
                offline.subscribe((isOffline) => {
                    if (wasOffline && !isOffline && this.dirty) this.save();
                    wasOffline = isOffline;
                }),
            ),
        );
    }

    /** Whether the page holds changes the server does not have yet. */
    get dirty(): boolean {
        return Object.keys(this.#pending()).length > 0;
    }

    /** Whether a save is running, for `aria-busy`. */
    get busy(): boolean {
        return this.saving.length > 0;
    }

    /** Why a field is not saved, while it still differs from the server. */
    errorFor(field: string): string | null {
        const error = this.errors[field];
        return error && field in this.#pending() ? error : null;
    }

    /** The first field in the page that failed: it carries the Retry. */
    get firstError(): string | null {
        return (
            Object.keys(this.#pending()).find((field) => this.errors[field]) ??
            null
        );
    }

    /** Save what is pending, after any save already running. */
    save(): Promise<void> {
        this.#queued = true;
        this.#running ??= this.#drain().finally(() => {
            this.#running = null;
        });
        return this.#running;
    }

    /** Save again, including what the server refused before. */
    retry(): Promise<void> {
        this.#refused.clear();
        return this.save();
    }

    /** Leave anyway, giving up what could not be saved. */
    leave(): void {
        this.blockedLeave = false;
        this.#leaving = true;
        this.#resume?.();
        this.#resume = null;
    }

    /** Let the page go without saving: it is about to be deleted. */
    release(): void {
        this.#leaving = true;
        this.#queued = false;
    }

    /** Guard the page again: the delete did not go through. */
    reclaim(): void {
        this.#leaving = false;
    }

    /** Stay on the page after a refused leave. */
    stay(): void {
        this.blockedLeave = false;
        this.#resume = null;
    }

    /** Send batches until nothing more is queued, stopping when the request
     *  does not go through. */
    async #drain(): Promise<void> {
        while (this.#queued) {
            this.#queued = false;
            const values = this.#pending();
            const batch = this.#prepare(
                (field) => this.#refused.get(field) !== values[field],
            );
            if (!batch) continue;
            if (get(offline)) {
                this.#fail(batch.fields, m.autosave_notSavedOffline());
                return;
            }
            // A read-only band refuses every change: said now, rather than
            // after a request the server turns down.
            const readOnly = get(readOnlyBand);
            if (readOnly !== null) {
                this.#fail(
                    batch.fields,
                    m.readOnly_actionUnavailable({ band: readOnly }),
                );
                return;
            }
            const failure = await this.#send(batch);
            if (!failure) continue;
            if (!failure.refused) return;
            if (batch.fields.length === 1) continue;
            // Refused together, the fields are sent one by one to find which
            // the server will not take: the others still get saved, and what
            // was waiting on them gets another go.
            let saved = false;
            for (const field of batch.fields) {
                const alone = this.#prepare((f) => f === field);
                if (!alone) continue;
                const result = await this.#send(alone);
                if (result === null) saved = true;
                else if (!result.refused) return;
            }
            if (saved) this.#queued = true;
        }
    }

    /** Send one batch and record what became of its fields. */
    async #send(batch: SaveBatch): Promise<Failure | null> {
        const values = this.#pending();
        this.saving = batch.fields;
        const timer = setTimeout(() => {
            this.slow = true;
        }, SLOW_AFTER_MS);
        let failure: Failure | null;
        try {
            const refusal = await batch.run();
            failure = refusal
                ? { message: refusal.message, refused: refusal.final }
                : null;
        } catch {
            failure = { message: m.autosave_notSaved(), refused: false };
        } finally {
            clearTimeout(timer);
            this.saving = [];
            this.slow = false;
        }
        if (!failure) {
            const errors = { ...this.errors };
            for (const field of batch.fields) {
                delete errors[field];
                this.#refused.delete(field);
            }
            this.errors = errors;
            return null;
        }
        if (failure.refused && batch.fields.length === 1)
            this.#refused.set(batch.fields[0], values[batch.fields[0]]);
        this.#fail(batch.fields, failure.message);
        return failure;
    }

    /** Record why the fields of a batch were not saved. */
    #fail(fields: string[], error: string): void {
        const errors = { ...this.errors };
        for (const field of fields) errors[field] = error;
        this.errors = errors;
    }
}

/** Statuses that turn a request down for what it is, rather than for now. */
function isFinal(status: number): boolean {
    return status >= 400 && status < 500 && status !== 408 && status !== 429;
}

/** Why the server did not save, as shown under the fields concerned. */
export async function refusal(response: Response): Promise<Refusal> {
    const reason = await readApiError(response, () => '');
    return {
        message: reason
            ? m.autosave_notSavedBecause({ reason })
            : m.autosave_notSaved(),
        final: isFinal(response.status),
    };
}
