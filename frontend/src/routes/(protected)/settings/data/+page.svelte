<script lang="ts">
import ProfileData from '#lib/components/ProfileData.svelte';
import * as m from '#lib/paraglide/messages.js';
</script>

<svelte:head>
	<title>{m.profile_yourData()} - {m.settings_heading()} - Fanfaron.app</title>
</svelte:head>

<ProfileData />
