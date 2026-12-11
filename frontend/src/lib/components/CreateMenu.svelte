<script lang="ts">
import FanfarePicker from '#lib/components/FanfarePicker.svelte';
import { goto } from '$app/navigation';

interface FanfareOption {
    name: string;
    slug: string;
    logo: string | null;
}

interface Props {
    open: boolean;
    fanfares: FanfareOption[];
    section: string;
    title: string;
    /** The button that opens it. See PickerSheet. */
    anchor?: () => HTMLElement | null;
}

let { open = $bindable(), fanfares, section, title, anchor }: Props = $props();
</script>

<FanfarePicker
	bind:open
	{fanfares}
	{title}
	{anchor}
	onpick={(slug) => goto(`/fanfare/${slug}/${section}/new`)}
/>
