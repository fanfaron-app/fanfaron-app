<script lang="ts">
interface Props {
    count?: number;
    lines?: number;
}

const { count = 3, lines = 2 }: Props = $props();
</script>

<!-- Cards for forms and detail panes. A list has a skeleton shaped like its
     rows instead: see SkeletonRows. -->
<div class="w-full space-y-3 skeleton-delayed" aria-hidden="true">
    {#each Array(count) as _}
        <div class="card preset-outlined-surface-200-800 p-4 space-y-2 animate-pulse motion-reduce:animate-none">
            {#each Array(lines) as _, i}
                <div class="h-4 bg-surface-200-800 rounded {i === 0 ? 'w-3/5' : 'w-2/5'}"></div>
            {/each}
        </div>
    {/each}
</div>
