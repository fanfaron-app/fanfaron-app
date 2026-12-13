<script lang="ts">
import { onMount } from 'svelte';
import LoginForm from '#lib/components/LoginForm.svelte';
import { forgetInvitation } from '#lib/invitation.ts';
import * as m from '#lib/paraglide/messages.js';

// Coming home means leaving the invitation link opened earlier in the tab:
// signing in from here no longer leads back to it. Following the link again
// does. Done once the page shows, not in its load: hovering a link to the
// home page runs the load too.
onMount(forgetInvitation);
</script>

<svelte:head>
	<title>{m.auth_loginTitle()}</title>
	<!-- The home page under one address, whatever the query or the host it
	     was reached by (a staging copy among them). -->
	<link rel="canonical" href="https://fanfaron.app/" />
	<meta property="og:url" content="https://fanfaron.app/" />
</svelte:head>

<section aria-labelledby="sign-in-heading" class="flex flex-col gap-6">
	<h2 id="sign-in-heading" class="sr-only text-xl font-semibold expanded:not-sr-only">{m.auth_signInHeading()}</h2>
	<LoginForm />
</section>
