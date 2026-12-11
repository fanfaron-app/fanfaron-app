<script lang="ts">
import BandAvatar from '#lib/components/BandAvatar.svelte';
import PickerSheet from '#lib/components/PickerSheet.svelte';
import * as m from '#lib/paraglide/messages.js';

interface FanfareOption {
    name: string;
    slug: string;
    logo: string | null;
}

interface Props {
    open: boolean;
    fanfares: FanfareOption[];
    title: string;
    onpick: (slug: string) => void;
    /** The button that opens it. See PickerSheet. */
    anchor?: () => HTMLElement | null;
}

let { open = $bindable(), fanfares, title, onpick, anchor }: Props = $props();

const groups = $derived([{ items: fanfares }]);
</script>

<PickerSheet
	bind:open
	{title}
	description={m.common_chooseBand()}
	{groups}
	value=""
	itemId={(fanfare) => fanfare.slug}
	itemLabel={(fanfare) => fanfare.name}
	{onpick}
	{anchor}
>
	{#snippet item(fanfare)}
		<span class="flex items-center gap-3">
			<BandAvatar logo={fanfare.logo} name={fanfare.name} size={40} />
			<span class="truncate">{fanfare.name}</span>
		</span>
	{/snippet}
</PickerSheet>
