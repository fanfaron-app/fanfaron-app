<script lang="ts">
import ProfilePersonal from '#lib/components/ProfilePersonal.svelte';
import * as m from '#lib/paraglide/messages.js';
</script>

<svelte:head>
	<title>{m.profile_personalInfo()} - {m.settings_heading()} - Fanfaron.app</title>
</svelte:head>

<ProfilePersonal />
