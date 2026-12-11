<script lang="ts">
import PickerSheet from '#lib/components/PickerSheet.svelte';
import * as m from '#lib/paraglide/messages.js';

interface GuestOption {
    id: string;
    user_name: string;
}

interface Props {
    open: boolean;
    guests: GuestOption[];
    onpick: (musicianId: string) => void;
}

let { open = $bindable(), guests, onpick }: Props = $props();

const groups = $derived([{ items: guests }]);
</script>

<PickerSheet
	bind:open
	title={m.events_addGuest()}
	description={m.events_addGuestHint()}
	{groups}
	value=""
	itemId={(guest) => guest.id}
	itemLabel={(guest) => guest.user_name}
	{onpick}
/>
