<script lang="ts">
import ProfilePersonal from '#lib/components/ProfilePersonal.svelte';
import * as m from '#lib/paraglide/messages.js';
</script>

<svelte:head>
	<title>{m.settings_heading()} - Fanfaron.app</title>
</svelte:head>

<!-- Personal is the default detail pane: shown here on desktop, while mobile
     lands on the master list and drills into /settings/personal. -->
<ProfilePersonal />
