<script lang="ts">
import { Dialog, Portal } from '@skeletonlabs/skeleton-svelte';
import { untrack } from 'svelte';
import PendingSpinner from '#lib/components/PendingSpinner.svelte';
import { type ConfirmAction, Confirmation } from '#lib/confirm.svelte.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    open: boolean;
    /** The question, shown above the description. Without it, the dialog is
     *  named for screen readers only. */
    title?: string;
    description: string;
    /** A consequence the caller cannot undo, shown under the description. */
    warning?: string;
    confirmLabel?: string;
    confirmClass?: string;
    /** Run on confirm. Return a promise to keep the dialog open, its button
     *  waiting, until it settles: it closes when the promise resolves to
     *  nothing, and shows the message it resolves to otherwise. */
    onConfirm: ConfirmAction;
    onCancel?: () => void;
}

let {
    open = $bindable(),
    title,
    description,
    warning,
    confirmLabel,
    confirmClass = 'btn preset-filled-error-500',
    onConfirm,
    onCancel,
}: Props = $props();

const confirmation = new Confirmation();

// Each opening starts without the last error, also when the page closed the
// dialog itself, as when it moves to another musician.
$effect.pre(() => {
    if (open) untrack(() => confirmation.reset());
});

// While the action runs, the dialog cannot close: its answer, an error above
// all, would have nowhere to show.
function handleOpenChange(details: { open: boolean }) {
    if (confirmation.pending) return;
    if (!details.open && open) {
        confirmation.reset();
        onCancel?.();
    }
    open = details.open;
}

function handleConfirm() {
    void confirmation.run(onConfirm, () => {
        open = false;
    });
}
</script>

<Dialog
    {open}
    onOpenChange={handleOpenChange}
    closeOnEscape={!confirmation.pending}
    closeOnInteractOutside={!confirmation.pending}
    role="alertdialog"
>
    <Portal>
        <Dialog.Backdrop class="fixed inset-0 z-50 bg-surface-950/60" />
        <Dialog.Positioner class="fixed inset-0 z-50 flex items-center justify-center p-4">
            <Dialog.Content class="card bg-surface-100-900 p-6 shadow-xl w-full max-w-sm space-y-4">
                {#if title}
                    <Dialog.Title class="text-lg font-semibold">{title}</Dialog.Title>
                {:else}
                    <Dialog.Title class="sr-only">{m.common_confirm()}</Dialog.Title>
                {/if}
                <Dialog.Description class="text-sm">{description}</Dialog.Description>
                {#if warning}
                    <p class="text-sm text-warning-600-400">{warning}</p>
                {/if}
                {#if confirmation.error}
                    <p role="alert" class="text-sm text-error-600-400">{confirmation.error}</p>
                {/if}
                <footer class="flex justify-end gap-2">
                    <!-- A plain button: Dialog.CloseTrigger is a button of its
                         own, which would hold this one and stay enabled. -->
                    <button
                        type="button"
                        class="btn preset-tonal"
                        disabled={confirmation.pending}
                        onclick={() => handleOpenChange({ open: false })}
                    >
                        {m.common_cancel()}
                    </button>
                    <button
                        type="button"
                        class={confirmClass}
                        aria-busy={confirmation.pending || undefined}
                        onclick={handleConfirm}
                    >
                        <PendingSpinner pending={confirmation.pending}>
                            {confirmLabel ?? m.common_confirm()}
                        </PendingSpinner>
                    </button>
                </footer>
            </Dialog.Content>
        </Dialog.Positioner>
    </Portal>
</Dialog>
