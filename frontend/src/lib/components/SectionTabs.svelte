<script lang="ts" module>
import type { LucideIcon } from '@lucide/svelte';

export interface SectionTab {
    value: string;
    label: string;
    icon: LucideIcon;
    href: string;
}
</script>

<script lang="ts">
import { hasTwoPanes } from '#lib/breakpoints.ts';
import { markLateralNavigation } from '#lib/view-transition.ts';

interface Props {
    tabs: SectionTab[];
    /** The tab on screen. During a swipe it is the one sliding in, before the
     *  route lands. */
    current: string;
    /** Names the group for screen readers. */
    label: string;
}

const { tabs, current, label }: Props = $props();

/** Tapping the other tab moves sideways, as a swipe does: the list slides
 *  under the tabs. Two panes keep their own transition, where the detail pane
 *  changes too. */
function onTab(event: MouseEvent, position: number): void {
    // A modified click opens the tab elsewhere: nothing moves here.
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey)
        return;
    if (hasTwoPanes()) return;
    const shown = tabs.findIndex((tab) => tab.value === current);
    if (position === shown) return;
    markLateralNavigation(position > shown ? 'next' : 'prev');
}
</script>

<!--
	The two views of a section (Pieces / Setlists, By musician / By event), drawn
	as MD3 segmented buttons, 40px high like the fields under them. Each one is
	a link to its view's URL, so it is exposed as a link with aria-current
	rather than as a radio or a tab, whose arrow-key behaviour a link does not
	have.

	vt-tabs: between the two tabs, the tabs keep their place while the list
	changes under them; arriving from another section they fade in with it.
-->
<nav aria-label={label} class="vt-tabs flex mb-3">
	{#each tabs as tab, position (tab.value)}
		{@const Icon = tab.icon}
		<a
			href={tab.href}
			onclick={(event) => onTab(event, position)}
			aria-current={current === tab.value ? 'page' : undefined}
			class="flex-1 flex items-center justify-center gap-1.5 h-10 pointer-coarse:h-12 px-2 border text-sm font-medium transition-colors {position === 0 ? 'rounded-l-lg' : ''} {position === tabs.length - 1 ? 'rounded-r-lg' : ''} {position > 0 ? 'border-l-0' : ''} {current === tab.value ? 'bg-surface-200-800 border-surface-300-700' : 'border-surface-200-800 text-surface-600-400 hover:bg-surface-100-900'}"
		>
			<Icon size={16} aria-hidden="true" />{tab.label}
		</a>
	{/each}
</nav>
