/**
 * What a confirm dialog does once its action is confirmed. An action that
 * returns nothing is done at once. One that returns a promise keeps the dialog
 * open while it runs: the dialog closes when the promise resolves to nothing,
 * and shows the message it resolves to otherwise.
 */

/** A confirmed action: nothing, or a promise of an error message. */
// biome-ignore lint/suspicious/noConfusingVoidType: an action that returns nothing is a plain handler, and the dialog closes at once after it
export type ConfirmAction = () => void | Promise<string | undefined | void>;

/** One dialog's confirmation: whether it runs, and why it failed. */
export class Confirmation {
    /** Whether the action is under way. */
    pending = $state(false);
    /** Why the last run failed, shown in the dialog. */
    error = $state<string | null>(null);

    /** Run the action, unless it is under way already. Calls `close` once it
     *  is done. */
    async run(action: ConfirmAction, close: () => void): Promise<void> {
        if (this.pending) return;
        this.error = null;
        const result = action();
        if (!(result instanceof Promise)) {
            close();
            return;
        }
        this.pending = true;
        try {
            const message = await result;
            if (message) this.error = message;
            else close();
        } finally {
            this.pending = false;
        }
    }

    /** Forget the last error, as the dialog closes. */
    reset(): void {
        this.error = null;
    }
}
