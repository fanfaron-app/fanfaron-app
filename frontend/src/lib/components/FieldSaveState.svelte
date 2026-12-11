<script lang="ts">
import { LoaderCircle } from '@lucide/svelte';
import type { AutoSaver } from '#lib/autosave.svelte.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    saver: AutoSaver;
    /** The key the page gives the field when it talks to the saver. */
    field: string;
    /** For the field's aria-describedby. */
    id?: string;
}

const { saver, field, id }: Props = $props();

const error = $derived(saver.errorFor(field));
</script>

<!-- What became of a field's last change. Nothing when it simply went
     through: only a refusal, or a save slow enough to wait on, shows. -->
{#if error}
	<p {id} class="flex flex-wrap items-center gap-x-2 text-xs text-error-600-400" role="alert">
		<span>{error}</span>
		{#if saver.firstError === field}
			<button type="button" class="relative inline-flex min-h-12 items-center rounded-full px-3 text-sm font-semibold text-primary-800-200 button-press" onclick={() => saver.retry()}>{m.autosave_retry()}</button>
		{/if}
	</p>
{:else if saver.slow && saver.saving.includes(field)}
	<p {id} class="flex items-center gap-1.5 text-xs text-surface-600-400" role="status">
		<LoaderCircle size={12} class="animate-spin" />{m.autosave_saving()}
	</p>
{/if}
