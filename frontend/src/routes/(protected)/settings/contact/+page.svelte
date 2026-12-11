<script lang="ts">
import ProfileContact from '#lib/components/ProfileContact.svelte';
import * as m from '#lib/paraglide/messages.js';
</script>

<svelte:head>
	<title>{m.settings_contact()} - {m.settings_heading()} - Fanfaron.app</title>
</svelte:head>

<ProfileContact />
