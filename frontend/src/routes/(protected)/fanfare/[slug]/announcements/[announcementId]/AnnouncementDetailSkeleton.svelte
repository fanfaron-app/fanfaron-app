<script lang="ts">
import Avatar from '#lib/components/Avatar.svelte';
import Markdown from '#lib/components/Markdown.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import { formatDateTime } from '#lib/format.ts';

interface Props {
    /** What the list row knew of the announcement, when a cached list had
     *  it. */
    seed?:
        | {
              content: string;
              author_name: string;
              author_avatar: string | null;
              attachments?: { id: string }[];
              created_at: string;
          }
        | undefined;
}

const { seed }: Props = $props();

// A long run of files fills the screen well before its last tiles.
const tiles = $derived(Math.min(seed?.attachments?.length ?? 0, 6));
</script>

<!-- The announcement page while it loads. The list row holds its text: it
     shows as it will, and its files are skeletons. With no row, the author
     and the text are skeletons too. -->
<section class="space-y-6" aria-busy="true">
	{#if seed}
		<div class="flex items-center gap-3 text-sm text-surface-400">
			<Avatar avatar={seed.author_avatar} name={seed.author_name} size="sm" />
			<div>
				<span>{seed.author_name}</span>
				<time class="block text-xs" datetime={seed.created_at}>{formatDateTime(seed.created_at)}</time>
			</div>
		</div>
		<Markdown content={seed.content} />
		{#if tiles > 0}
			<ul class="grid gap-3 grid-cols-[repeat(auto-fill,minmax(7rem,1fr))] skeleton-delayed" aria-hidden="true">
				{#each { length: tiles } as _}
					<li class="aspect-square rounded-lg bg-surface-200-800 animate-pulse motion-reduce:animate-none"></li>
				{/each}
			</ul>
		{/if}
	{:else}
		<div class="space-y-6 skeleton-delayed" aria-hidden="true">
			<div class="flex items-center gap-3 text-sm animate-pulse motion-reduce:animate-none">
				<span class="size-8 shrink-0 rounded-full bg-surface-200-800"></span>
				<div>
					<span class="block"><TextBar length={14} /></span>
					<span class="block text-xs"><TextBar length={18} /></span>
				</div>
			</div>
			<div class="space-y-1 animate-pulse motion-reduce:animate-none">
				{#each [36, 40, 32, 22] as length}
					<p><TextBar {length} /></p>
				{/each}
			</div>
		</div>
	{/if}
</section>
