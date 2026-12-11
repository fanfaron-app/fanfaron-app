<script lang="ts">
import { Dialog, Portal } from '@skeletonlabs/skeleton-svelte';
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
    onConfirm: () => void;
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

function handleOpenChange(details: { open: boolean }) {
    if (!details.open && open) {
        onCancel?.();
    }
    open = details.open;
}

function handleConfirm() {
    open = false;
    onConfirm();
}
</script>

<Dialog {open} onOpenChange={handleOpenChange} role="alertdialog">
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
                <footer class="flex justify-end gap-2">
                    <Dialog.CloseTrigger>
                        <button type="button" class="btn preset-tonal">
                            {m.common_cancel()}
                        </button>
                    </Dialog.CloseTrigger>
                    <button
                        type="button"
                        class={confirmClass}
                        onclick={handleConfirm}
                    >
                        {confirmLabel ?? m.common_confirm()}
                    </button>
                </footer>
            </Dialog.Content>
        </Dialog.Positioner>
    </Portal>
</Dialog>
