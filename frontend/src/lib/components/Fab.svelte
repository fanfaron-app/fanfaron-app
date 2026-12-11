<script lang="ts">
import { Plus } from '@lucide/svelte';
import type { Snippet } from 'svelte';
import { untrack } from 'svelte';
import { writeGuard } from '#lib/offline/guard.ts';
import { portal } from '#lib/portal.ts';
import { fab } from '#lib/stores/fab.svelte.ts';

interface Props {
    label: string;
    href?: string;
    onclick?: (event: MouseEvent) => void;
    icon?: Snippet;
}

const { label, href, onclick, icon }: Props = $props();

// Signal presence so layouts reserve bottom space for the FAB only when shown.
// untrack the counter read/write so this effect runs once on mount (not on
// every count change, which would loop).
$effect(() => {
    untrack(() => {
        fab.count += 1;
    });
    return () => {
        fab.count -= 1;
    };
});

// Both thresholds, and they say different things. The FAB exists as long as
// there is one pane, which is what Material prescribes for compact and medium
// alike — but it only has to clear the bottom bar while the bar is there, so
// past 600 it drops to the plain corner inset.
//
// `expanded:hidden` is paired with the action buttons in BandHeader and
// ScopeHeader, which appear at the same threshold. Move one without the other
// and the primary action shows up twice between 600 and 840 — a create button
// in the header and this FAB, both pointing at the same route.
const cls =
    'vt-fab fixed z-30 right-4 bottom-(--fab-bottom) size-(--fab-size) rounded-2xl shadow-lg flex items-center justify-center preset-filled-primary-500 transition-all duration-200 expanded:hidden';
</script>

{#if onclick}
    <button
        use:portal
        use:writeGuard
        type="button"
        {onclick}
        class="{cls} hover:shadow-xl active:scale-95 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-700-300"
        style:transform="translateY(clamp(0px, var(--keyboard-height), 100%))"
        aria-label={label}
    >
        {#if icon}{@render icon()}{:else}<Plus size={24} />{/if}
    </button>
{:else}
    <a
        use:portal
        use:writeGuard
        {href}
        class="{cls} hover:shadow-xl active:scale-95 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-700-300"
        style:transform="translateY(clamp(0px, var(--keyboard-height), 100%))"
        aria-label={label}
    >
        {#if icon}{@render icon()}{:else}<Plus size={24} />{/if}
    </a>
{/if}
