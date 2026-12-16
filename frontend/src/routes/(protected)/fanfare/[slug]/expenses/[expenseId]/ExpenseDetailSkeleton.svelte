<script lang="ts">
import Avatar from '#lib/components/Avatar.svelte';
import Markdown from '#lib/components/Markdown.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import { formatAmount, formatDateTime } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** What the list row knew of the claim, when a cached list had it. */
    seed?:
        | {
              comment: string | null;
              amount: number;
              musician_name: string;
              musician_avatar: string | null;
              attachments: { id: string }[];
              created_at: string;
          }
        | undefined;
}

const { seed }: Props = $props();

// The receipts of a claim are few: a long run would not fit the screen.
const receipts = $derived(Math.min(seed?.attachments.length ?? 0, 4));

const PULSE = 'animate-pulse motion-reduce:animate-none';
</script>

<!-- The claim page while it loads. The list row holds who filed it, when,
     its comment and what was spent: they show as they will. What the board
     decides and the receipts are skeletons. -->
<section class="space-y-6" aria-busy="true">
	<div class="space-y-4">
		{#if seed}
			<div class="flex items-center gap-3">
				<Avatar avatar={seed.musician_avatar} name={seed.musician_name} size="sm" />
				<div>
					<p class="font-medium">{seed.musician_name}</p>
					<p class="text-xs text-surface-500">{formatDateTime(seed.created_at)}</p>
				</div>
			</div>
			{#if seed.comment}
				<div>
					<p class="text-sm text-surface-500 mb-1">{m.expenses_comment()}</p>
					<Markdown content={seed.comment} class="text-sm" />
				</div>
			{/if}
		{:else}
			<div class="skeleton-delayed" aria-hidden="true">
				<div class="flex items-center gap-3 {PULSE}">
					<span class="size-8 shrink-0 rounded-full bg-surface-200-800"></span>
					<div>
						<p class="font-medium"><TextBar length={14} /></p>
						<p class="text-xs"><TextBar length={18} /></p>
					</div>
				</div>
			</div>
		{/if}

		<!-- The amounts, as a narrow card shows them: a row each. -->
		<div class="card preset-outlined-surface-200-800 p-4 space-y-3">
			<div class="flex items-center justify-between gap-3">
				<span class="text-sm text-surface-600-400">{m.expenses_spent()}</span>
				{#if seed}
					<span class="font-semibold text-lg tabular-nums">{formatAmount(seed.amount)}</span>
				{:else}
					<span class="font-semibold text-lg skeleton-delayed" aria-hidden="true"><span class={PULSE}><TextBar length={6} /></span></span>
				{/if}
			</div>
			<div class="skeleton-delayed" aria-hidden="true">
				<div class="flex items-center justify-between gap-3 {PULSE}">
					<span class="text-sm"><TextBar length={12} /></span>
					<span class="font-semibold text-lg"><TextBar length={6} /></span>
				</div>
			</div>
		</div>

		{#if receipts > 0}
			<div class="skeleton-delayed" aria-hidden="true">
				<p class="text-sm text-surface-500 mb-2">{m.expenses_attachments()}</p>
				<ul class="grid grid-cols-1 gap-2 medium:grid-cols-2">
					{#each { length: receipts } as _}
						<li class="card preset-outlined-surface-200-800 p-3 flex items-center gap-2 {PULSE}">
							<span class="size-10 shrink-0 rounded bg-surface-200-800"></span>
							<span class="text-xs"><TextBar length={16} /></span>
						</li>
					{/each}
				</ul>
			</div>
		{/if}
	</div>
</section>
