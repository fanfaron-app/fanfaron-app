<script lang="ts">
import { CloudOff } from '@lucide/svelte';
import type { AutoSaver } from '#lib/autosave.svelte.ts';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import * as m from '#lib/paraglide/messages.js';
import { offline } from '#lib/stores/network.ts';

interface Props {
    saver: AutoSaver;
}

const { saver }: Props = $props();
</script>

<!-- What an edit page without a Save button says about saving as a whole:
     that nothing can change offline, and, when leaving with something not
     saved, whether to leave anyway. Each field says the rest on its own. -->
{#if $offline}
	<p class="flex items-center gap-1.5 text-sm text-surface-600-400" role="status">
		<CloudOff size={14} />{m.autosave_offline()}
	</p>
{/if}

<ConfirmDialog
	open={saver.blockedLeave}
	description={saver.firstError ? m.autosave_leaveFailed() : m.autosave_leaveInvalid()}
	confirmLabel={m.autosave_leave()}
	onConfirm={() => saver.leave()}
	onCancel={() => saver.stay()}
/>
