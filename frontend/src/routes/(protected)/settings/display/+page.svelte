<script lang="ts">
import ProfileDisplay from '#lib/components/ProfileDisplay.svelte';
import * as m from '#lib/paraglide/messages.js';
</script>

<svelte:head>
	<title>{m.profile_display()} - {m.settings_heading()} - Fanfaron.app</title>
</svelte:head>

<ProfileDisplay />
