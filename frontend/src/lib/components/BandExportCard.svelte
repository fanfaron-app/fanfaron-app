<script lang="ts">
import { Download } from '@lucide/svelte';
import {
    createMutation,
    createQuery,
    useQueryClient,
} from '@tanstack/svelte-query';
import {
    type BandExport,
    bandExportOptions,
    bandExportPath,
} from '#lib/bandExport.ts';
import { writeErrorMessage } from '#lib/errors.ts';
import { displayLocale, formatBytes } from '#lib/format.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { qk, queryErrorMessage } from '#lib/query.ts';

// The export of the whole band, for its board: ask for it, wait for it, then
// download it. The archive can weigh a lot, so the link leads straight to it
// rather than through the page's memory.
const { slug, headingLevel = 2 }: { slug: string; headingLevel?: 2 | 3 } =
    $props();

const queryClient = useQueryClient();
const exportQuery = createQuery(() => bandExportOptions(slug));
let error = $state('');

const current = $derived(exportQuery.data ?? null);
const preparing = $derived(current?.status === 'preparing');
const ready = $derived(current?.status === 'ready' && !!current.url);

const requestMutation = createMutation(() => ({
    mutationFn: () => writeJson<BandExport>('POST', bandExportPath(slug)),
    onSuccess: (started: BandExport) => {
        queryClient.setQueryData(qk.bandExport(slug), started);
    },
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.exports_failed);
    },
}));

/** Ask the server for a new archive. */
function request() {
    if (blockedOffline()) return;
    error = '';
    requestMutation.mutate();
}

/** The last day the archive can be downloaded, in France as in the mail
 *  that says it is ready. */
function lastDay(item: BandExport): string {
    if (!item.expires_at) return '';
    const day = new Date(Date.parse(item.expires_at) - 24 * 3600 * 1000);
    return day.toLocaleDateString(displayLocale(), {
        year: 'numeric',
        month: 'long',
        day: 'numeric',
        timeZone: 'Europe/Paris',
    });
}
</script>

<section class="space-y-4" aria-labelledby="exports-band">
	<div class="space-y-1">
		<svelte:element this={`h${headingLevel}`} id="exports-band" class="text-base font-semibold">{m.exports_bandTitle()}</svelte:element>
		<p class="text-sm text-surface-500">{m.exports_bandHint()}</p>
	</div>

	{#if preparing}
		<p class="text-sm" role="status">{m.exports_bandPreparing()}</p>
	{:else if ready && current}
		<p class="text-sm">
			{m.exports_bandReady({ size: formatBytes(current.size ?? 0), date: lastDay(current) })}
		</p>
		<a href={current.url} class="btn preset-filled-primary-500 w-full">
			<Download size={18} aria-hidden="true" />
			{m.exports_bandDownload()}
		</a>
	{:else if current?.status === 'failed'}
		<p class="text-sm text-error-600-400">{m.exports_bandFailed()}</p>
	{:else if current?.status === 'expired'}
		<p class="text-sm">{m.exports_bandExpired()}</p>
	{:else if exportQuery.isError}
		<p class="text-sm text-error-600-400" role="alert">{queryErrorMessage(exportQuery.error, m.exports_failed)}</p>
	{/if}

	{#if !preparing && !exportQuery.isPending}
		<button
			type="button"
			class="btn w-full {ready ? 'preset-tonal' : 'preset-filled-primary-500'}"
			disabled={requestMutation.isPending}
			onclick={request}
		>
			{requestMutation.isPending ? m.exports_bandRequesting() : m.exports_bandRequest()}
		</button>
	{/if}
	{#if error}
		<p class="text-sm text-error-600-400" role="alert">{error}</p>
	{/if}
</section>
