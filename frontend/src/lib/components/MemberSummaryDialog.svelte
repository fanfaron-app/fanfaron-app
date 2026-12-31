<script lang="ts">
import { X } from '@lucide/svelte';
import { Dialog, Portal } from '@skeletonlabs/skeleton-svelte';
import { createQuery } from '@tanstack/svelte-query';
import { garmentCutLabel, summarizeGarments } from '#lib/logistics.ts';
import * as m from '#lib/paraglide/messages.js';
import type { MusicianItem } from '#lib/queries/musicians.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';

interface Props {
    open: boolean;
    slug: string;
}

let { open = $bindable(), slug }: Props = $props();

// The same query key the master list reads, so this opens on data already in
// hand: no request, no spinner, and it works with the app offline. The counts
// are a view of the roster, not a second source of truth about it.
const query = createQuery(() => musiciansOptions(slug));

const summary = $derived(summarizeGarments(query.data ?? []));
</script>

<Dialog {open} onOpenChange={(details) => { open = details.open; }}>
	<Portal>
		<Dialog.Backdrop class="fixed inset-0 z-50 bg-surface-950/60" />
		<Dialog.Positioner class="fixed inset-0 z-50 flex items-center justify-center p-4">
			<Dialog.Content class="card bg-surface-100-900 shadow-xl w-full max-w-md max-h-[80vh] flex flex-col">
				<!-- The header does not scroll with the counts: a band with two
				     cuts and six sizes pushes a footer button out of sight, and
				     the way out of a dialog must not be something you scroll to. -->
				<header class="flex items-center justify-between gap-2 p-6 pb-3">
					<!-- A real heading inside the title element: the dialog is
					     labelled by it either way, but a heading is also what a
					     screen reader jumps between. -->
					<Dialog.Title>
						<h2 class="text-lg font-bold">{m.musicians_summary()}</h2>
					</Dialog.Title>
					<!-- The trigger renders its own button: styling it directly
					     rather than nesting one inside, which produced two nested
					     buttons both named "Close". -->
					<Dialog.CloseTrigger
						class="btn-icon preset-tonal shrink-0"
						aria-label={m.common_close()}
					>
						<X size={20} />
					</Dialog.CloseTrigger>
				</header>

				<div class="overflow-y-auto scrollbar-hint px-6 pb-6 space-y-5">
					<div class="space-y-1">
						<h3 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400">{m.musicians_summaryHeadcount()}</h3>
						<dl class="grid grid-cols-3 gap-2 text-center">
							<div>
								<dt class="text-xs text-surface-500">{m.musicians_summaryActive()}</dt>
								<dd class="text-xl font-bold">{summary.headcount.active}</dd>
							</div>
							<div>
								<dt class="text-xs text-surface-500">{m.musicians_summaryGuests()}</dt>
								<dd class="text-xl font-bold">{summary.headcount.guests}</dd>
							</div>
							<div>
								<dt class="text-xs text-surface-500">{m.musicians_summaryTotal()}</dt>
								<dd class="text-xl font-bold">{summary.headcount.total}</dd>
							</div>
						</dl>
				</div>

				<div class="space-y-3">
					<h3 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400">{m.musicians_summaryGarments()}</h3>

					{#if summary.groups.length === 0}
						<p class="text-sm text-surface-500">{m.musicians_summaryEmpty()}</p>
					{:else}
						{#each summary.groups as group (group.cut)}
							<div class="space-y-1">
								<div class="flex items-baseline justify-between gap-2">
									<span class="text-sm font-semibold">{garmentCutLabel(group.cut)}</span>
									<span class="text-xs text-surface-500">{group.total}</span>
								</div>
								<table class="w-full text-sm">
									<thead>
										<tr class="text-xs text-surface-500 text-right">
											<th scope="col" class="text-left font-medium">{m.musicians_summarySize()}</th>
											<th scope="col" class="font-medium">{m.musicians_summaryActive()}</th>
											<th scope="col" class="font-medium">{m.musicians_summaryGuests()}</th>
											<th scope="col" class="font-medium">{m.musicians_summaryTotal()}</th>
										</tr>
									</thead>
									<tbody>
										{#each group.rows as row (row.size)}
											<tr class="text-right border-t border-surface-200-800">
												<th scope="row" class="text-left font-medium py-1">{row.size}</th>
												<td class="text-surface-600-400">{row.active}</td>
												<td class="text-surface-600-400">{row.guests}</td>
												<td class="font-semibold">{row.total}</td>
											</tr>
										{/each}
									</tbody>
								</table>
							</div>
						{/each}
					{/if}

					<!-- Shown even at zero once somebody has answered: the board
					     reads this to decide how many to order, and a missing
					     answer is the difference between enough shirts and not. -->
					{#if summary.unspecified.total > 0}
						<p class="text-sm text-surface-500">
							{m.logistics_notSpecified()} · {summary.unspecified.total}
						</p>
					{/if}
				</div>

				</div>
			</Dialog.Content>
		</Dialog.Positioner>
	</Portal>
</Dialog>
