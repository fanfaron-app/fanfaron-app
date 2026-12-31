<script lang="ts">
import SectionDisc from '#lib/components/SectionDisc.svelte';
import Tooltip from '#lib/components/Tooltip.svelte';
import type { SectionCount } from '#lib/event-musicians.ts';
import * as m from '#lib/paraglide/messages.js';
import { PLAYABILITY_LABELS } from '#lib/playability.ts';

interface Props {
    sections: SectionCount[];
    /** The musician list, opened on a section: each chip is a link. */
    href?: (anchor: string) => string;
    /** Go to a section on the page itself: each chip is a button. */
    onpick?: (anchor: string) => void;
    /** Under the "Sections" heading, as in "Who is coming"; without, at the
     *  top of the list's own sections view. */
    heading?: boolean;
}

const { sections, href, onpick, heading = true }: Props = $props();

const headingId = $props.id();

const CHIP =
    'relative flex h-9 pointer-coarse:h-12 items-center gap-2.5 rounded-full border border-surface-200-800 pl-1 pr-2.5 text-sm button-press';
</script>

<!-- What a chip holds: who comes, and on the disc's badge whether that is
     enough. The "maybe" are in the badge, and spoken in full. Named by its
     content rather than an aria-label, so the name holds the numbers on
     screen (WCAG 2.5.3): the section and its state are spoken around them. -->
{#snippet content(section: SectionCount)}
	<span class="sr-only">{section.name}</span>
	<SectionDisc kind={section.kind} status={section.status} maybe={section.maybe} data-section-status={section.status ?? undefined} />
	<span class="font-bold tabular-nums">{section.present}</span>
	{#if section.maybe > 0}
		<span class="sr-only">{m.eventDetail_maybeCount({ count: section.maybe })}</span>
	{/if}
	{#if section.status}
		<span class="sr-only">{PLAYABILITY_LABELS[section.status]()}</span>
	{/if}
{/snippet}

<!-- The count of each section: in "Who is coming" for the board, each chip
     leads to the list; at the top of the list, to the section below. With a
     mouse, the section's name shows in a tooltip. -->
<section aria-labelledby={heading ? headingId : undefined} aria-label={heading ? undefined : m.eventDetail_viewSections()} class="space-y-2">
	{#if heading}
		<h3 id={headingId} class="text-xs font-semibold text-surface-600-400">{m.eventDetail_viewSections()}</h3>
	{/if}
	<div class="flex flex-wrap gap-1.5">
		{#each sections as section (section.anchor)}
			<Tooltip label={section.name}>
				{#snippet trigger(attrs)}
					{#if href}
						<a {...attrs} href={href(section.anchor)} data-section-chip={section.anchor} class={CHIP}>
							{@render content(section)}
						</a>
					{:else}
						<button {...attrs} type="button" data-section-chip={section.anchor} class={CHIP} onclick={() => onpick?.(section.anchor)}>
							{@render content(section)}
						</button>
					{/if}
				{/snippet}
			</Tooltip>
		{/each}
	</div>
</section>
