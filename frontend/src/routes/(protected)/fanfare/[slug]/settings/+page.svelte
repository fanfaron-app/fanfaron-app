<script lang="ts">
import { Settings2 } from '@lucide/svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { placeInBand } from '#lib/members.ts';
import * as m from '#lib/paraglide/messages.js';

const { data } = $props();

// The musician's place in the band, under the title.
const roleSentence = $derived(placeInBand(data.musician));
</script>

<svelte:head>
	<title>{m.settings_heading()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<!-- One line of the settings menu leads here: the app bar leads back to it. -->
<PageHeader title={data.fanfare.name} subtitle={roleSentence} backHref="/settings" />

<EmptyState icon={Settings2} message={m.settings_selectHint()} />
