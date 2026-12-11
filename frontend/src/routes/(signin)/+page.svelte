<script lang="ts">
import LoginForm from '#lib/components/LoginForm.svelte';
import * as m from '#lib/paraglide/messages.js';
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
