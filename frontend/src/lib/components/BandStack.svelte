<script lang="ts">
import BandAvatar from '#lib/components/BandAvatar.svelte';

interface Band {
    name: string;
    slug: string;
    logo: string | null;
}

interface Props {
    /** The bands to show. Only the first three appear. */
    bands: Band[];
    /** Width and height of each logo, in px. */
    size?: 24 | 28;
}

const { bands, size = 28 }: Props = $props();
</script>

<!-- The logos of the bands the aggregated scope covers, overlapped. The ring
     takes the colour of the bar behind them, so each logo stands apart. -->
<span class="flex shrink-0">
	{#each bands.slice(0, 3) as f (f.slug)}
		<!-- The border goes on a box around the logo, which keeps its size. -->
		<span class="separator-ring -m-0.5 rounded-full not-first:-ml-3.5">
			<BandAvatar logo={f.logo} name={f.name} {size} />
		</span>
	{/each}
</span>
