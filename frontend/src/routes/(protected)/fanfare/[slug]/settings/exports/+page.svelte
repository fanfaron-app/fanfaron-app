<script lang="ts">
import BandExportCard from '#lib/components/BandExportCard.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import {
    lastYear,
    REPORT_MEDIA_TYPE,
    reportFileName,
    reportPath,
} from '#lib/exports.ts';
import { featureAvailable } from '#lib/features.ts';
import { downloadApiFile } from '#lib/file-actions.ts';
import * as m from '#lib/paraglide/messages.js';
import { getLocale } from '#lib/paraglide/runtime.js';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const { data } = $props();

const slug = $derived(page.params.slug ?? '');

// Board-only page: a plain member is sent back to the settings hub.
$effect(() => {
    if (!data.musician.is_board) goto(`/fanfare/${slug}/settings`);
});

const period = lastYear(new Date());
let start = $state(period.start);
let end = $state(period.end);
let downloading = $state(false);
let error = $state('');

const validPeriod = $derived(!!start && !!end && start <= end);

/** Download the report of the period. */
async function download() {
    downloading = true;
    error = '';
    try {
        await downloadApiFile(
            reportPath(slug, {
                start,
                end,
                timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
                lang: getLocale(),
            }),
            {
                fileName: reportFileName(slug, start, end),
                mimeType: REPORT_MEDIA_TYPE,
            },
        );
    } catch {
        error = m.exports_failed();
    } finally {
        downloading = false;
    }
}
</script>

<svelte:head>
	<title>{m.settings_exports()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.settings_exports()} backHref={`/fanfare/${slug}/settings`} />

<section class="space-y-4" aria-labelledby="exports-report">
	<div class="space-y-1">
		<h2 id="exports-report" class="text-base font-semibold">{m.exports_reportTitle()}</h2>
		<p class="text-sm text-surface-500">
			{featureAvailable(data.fanfare, 'expenses') ? m.exports_reportHint() : m.exports_reportHintEvents()}
		</p>
	</div>

	<div class="grid grid-cols-2 gap-3">
		<label class="label">
			<span class="field-label">{m.exports_from()}</span>
			<input type="date" class="input" bind:value={start} max={end} />
		</label>
		<label class="label">
			<span class="field-label">{m.exports_to()}</span>
			<input type="date" class="input" bind:value={end} min={start} />
		</label>
	</div>

	<button
		type="button"
		class="btn preset-filled-primary-500 w-full"
		disabled={!validPeriod || downloading}
		onclick={download}
	>
		{downloading ? m.exports_downloading() : m.exports_download()}
	</button>
	{#if error}
		<p class="text-sm text-error-600-400" role="alert">{error}</p>
	{/if}
</section>

{#if data.musician.is_board}
	<div class="mt-10">
		<BandExportCard {slug} />
	</div>
{/if}
