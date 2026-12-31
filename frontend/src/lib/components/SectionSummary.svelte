<script lang="ts">
import { Check } from '@lucide/svelte';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import SectionCount from '#lib/components/SectionCount.svelte';
import Tooltip from '#lib/components/Tooltip.svelte';
import type { SectionCount as Section } from '#lib/event-musicians.ts';
import * as m from '#lib/paraglide/messages.js';
import { PLAYABILITY_LABELS } from '#lib/playability.ts';

interface Props {
    sections: Section[];
    /** The musician list, opened on a section. */
    href: (anchor: string) => string;
    /** The musician list, with every section. */
    allHref: string;
}

const { sections, href, allHref }: Props = $props();

/** The narrowest a tile gets, in rem: the minimum of the grid below. */
const TILE_WIDTH = 3.75;

let width = $state(0);
// The complete sections show too when everything fits on one row. Otherwise
// they are only counted, to keep the summary short.
const oneRow = $derived.by(() => {
    if (width === 0) return false;
    const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
    return sections.length * TILE_WIDTH * rem <= width;
});
const shown = $derived(
    oneRow ? sections : sections.filter((section) => !section.complete),
);
const hidden = $derived(sections.length - shown.length);

const TILE =
    'relative flex min-h-15 min-w-0 flex-col items-center gap-0.5 rounded-lg py-1 button-press';
</script>

<!-- The sections of an event, for the board: one tile each when they fit on
     one row, else the ones to complete, then how many are complete. Each tile leads to the musician list.
     A tile is named by its content: the section, its count in words, and its
     state. With a mouse, the section's name shows in a tooltip. -->
<section bind:clientWidth={width} aria-label={m.eventDetail_viewSections()}>
	{#if shown.length === 0}
		<p class="flex items-center gap-2 text-sm">
			<Check size={20} class="shrink-0 text-success-700-300" aria-hidden="true" />
			{m.eventDetail_allSectionsComplete()}
		</p>
	{:else}
		<div class="grid grid-cols-[repeat(auto-fill,minmax(3.75rem,1fr))] gap-y-1">
			{#each shown as section (section.anchor)}
				<Tooltip label={section.name}>
					{#snippet trigger(attrs)}
						<a {...attrs} href={href(section.anchor)} data-section-chip={section.anchor} class={TILE}>
							<span class="sr-only">{section.name}</span>
							<span class="grid h-7 place-items-center"><InstrumentIcon kind={section.kind} size={22} /></span>
							<SectionCount present={section.present} maybe={section.maybe} minimum={section.minimum} status={section.status} showMinimum={false} />
							{#if section.status}
								<span class="sr-only">{PLAYABILITY_LABELS[section.status]()}</span>
							{/if}
						</a>
					{/snippet}
				</Tooltip>
			{/each}
			{#if hidden > 0}
				<a href={allHref} class={TILE} data-sections-complete>
					<span class="grid h-7 place-items-center text-success-700-300"><Check size={22} aria-hidden="true" /></span>
					<span class="text-center text-xs leading-5 text-surface-600-400">{m.eventDetail_completeCount({ count: hidden })}</span>
				</a>
			{/if}
		</div>
	{/if}
</section>
