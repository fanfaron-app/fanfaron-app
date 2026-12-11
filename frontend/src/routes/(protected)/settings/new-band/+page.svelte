<script lang="ts">
import BandCreateForm from '#lib/components/BandCreateForm.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import * as m from '#lib/paraglide/messages.js';
</script>

<svelte:head>
	<title>{m.createBand_title()}</title>
</svelte:head>

<PageHeader title={m.createBand_cta()} backHref="/settings" />

<!-- Unboxed: the detail pane already frames it, like the other profile panes.
     No cancel button either — the header back (mobile) and the rail (desktop)
     are the way out, matching the sibling panes. -->
<div class="space-y-6">
	<BandCreateForm boxed={false} />
</div>
