<script lang="ts">
import BandCreateForm from '#lib/components/BandCreateForm.svelte';
import { homeHref, inAggregate } from '#lib/nav.ts';
import { hasNoBand } from '#lib/onboarding.ts';
import * as m from '#lib/paraglide/messages.js';
import { userFanfares } from '#lib/stores/auth.ts';

const activeFanfares = $derived($userFanfares.filter(inAggregate));
// The demo band does not count: its owner is still founding their first band.
const hasActiveBands = $derived(!hasNoBand($userFanfares));
</script>

<svelte:head>
    <title>{m.createBand_title()}</title>
</svelte:head>

<main class="vt-content container mx-auto max-w-md p-4 medium:p-8 space-y-6">
    <header class="space-y-1 text-center">
        <h1 class="text-2xl font-bold">{m.createBand_heading()}</h1>
        <p class="text-surface-600-400">
            {hasActiveBands ? m.createBand_subtitle() : m.createBand_welcomeSubtitle()}
        </p>
        <!-- Above the form: below it, nobody noticed it. -->
        {#if !hasActiveBands}
            <p class="text-sm text-surface-600-400">{m.createBand_inviteHint()}</p>
        {/if}
    </header>

    <!-- Without a band, back to the choice between creating one and the demo. -->
    <BandCreateForm cancelHref={hasActiveBands ? homeHref(activeFanfares) : '/start'} />
</main>
