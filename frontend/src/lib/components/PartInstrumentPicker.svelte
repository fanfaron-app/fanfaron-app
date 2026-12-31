<script lang="ts">
import { Plus } from '@lucide/svelte';
import InstrumentChip from '#lib/components/InstrumentChip.svelte';
import InstrumentRow from '#lib/components/InstrumentRow.svelte';
import Sheet from '#lib/components/Sheet.svelte';
import { ALL_INSTRUMENT_KINDS } from '#lib/instruments.ts';
import * as m from '#lib/paraglide/messages.js';
import type { InstrumentOption } from '#lib/pieces.ts';

/** The instruments a part is written for: one chip per instrument of the
 *  line-up, then the other instruments picked for it, such as the conductor,
 *  and a chip that offers the rest of the catalog. */

interface Props {
    /** The band's line-up. */
    lineUp: InstrumentOption[];
    /** Instruments the band already keeps sheet music for without playing. */
    others: InstrumentOption[];
    /** The picked instruments the band has, by id. */
    ids: string[];
    /** The picked catalog kinds the band has no instrument for yet. */
    kinds: string[];
}

let {
    lineUp,
    others,
    ids = $bindable(),
    kinds = $bindable(),
}: Props = $props();

let sheetOpen = $state(false);

/** Other instruments picked for this part, by id or by kind, as chips. */
const pickedOthers = $derived([
    ...others
        .filter((o) => ids.includes(o.id))
        .map((o) => ({ key: o.id, kind: o.kind })),
    ...kinds.map((kind) => ({ key: kind, kind })),
]);

/** The catalog kinds outside the line-up, which the sheet offers. */
const offered = $derived(
    ALL_INSTRUMENT_KINDS.filter((kind) => !lineUp.some((i) => i.kind === kind)),
);

/** Pick or drop an instrument of the line-up. */
function toggle(id: string) {
    ids = ids.includes(id) ? ids.filter((i) => i !== id) : [...ids, id];
}

/** Drop an other instrument, picked by id or by kind. */
function drop(key: string) {
    ids = ids.filter((i) => i !== key);
    kinds = kinds.filter((k) => k !== key);
}

/** Pick an instrument outside the line-up: by id when the band already keeps
 *  it, by kind otherwise. */
function pick(kind: string) {
    sheetOpen = false;
    const known = others.find((o) => o.kind === kind);
    if (known) {
        if (!ids.includes(known.id)) ids = [...ids, known.id];
    } else if (!kinds.includes(kind)) {
        kinds = [...kinds, kind];
    }
}
</script>

<div class="flex flex-wrap gap-1.5 pointer-coarse:gap-y-2">
	{#each lineUp as inst (inst.id)}
		<InstrumentChip kind={inst.kind} pressed={ids.includes(inst.id)} onclick={() => toggle(inst.id)} />
	{/each}
	{#each pickedOthers as other (other.key)}
		<InstrumentChip kind={other.kind} pressed onclick={() => drop(other.key)} />
	{/each}
	<button type="button" class="btn btn-sm pointer-coarse:h-10 rounded-full ring ring-inset ring-surface-300-700" onclick={() => (sheetOpen = true)}>
		<Plus size={16} />
		{m.partitions_otherInstrument()}
	</button>
</div>

<Sheet bind:open={sheetOpen} title={m.partitions_otherInstruments()} bleed>
	<div class="flex flex-col">
		{#each offered as kind (kind)}
			<button type="button" class="relative row-press flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-surface-200-800" onclick={() => pick(kind)}>
				<span class="min-w-0 flex-1"><InstrumentRow {kind} /></span>
			</button>
		{/each}
	</div>
</Sheet>
