<script lang="ts">
import { CircleArrowUp } from '@lucide/svelte';
import { clientPlatform } from '#lib/client-version.ts';
import BlockingScreen from '#lib/components/BlockingScreen.svelte';
import * as m from '#lib/paraglide/messages.js';

// Shown when the API no longer serves this version of the app. In a browser, a
// reload is the update: the service worker never serves a page from its cache
// while online. The packaged app updates from its store. Retrying there helps
// when the minimum was lowered again.
const PLAY_URL = 'https://play.google.com/store/apps/details?id=app.fanfaron';

const platform = clientPlatform();
const fromStore = platform === 'android' || platform === 'ios';

/** Load the app again. */
function reload() {
    location.reload();
}
</script>

<BlockingScreen
	icon={CircleArrowUp}
	title={m.outdated_title()}
	body={fromStore ? m.outdated_bodyStore() : m.outdated_bodyWeb()}
>
	{#if platform === 'android'}
		<a href={PLAY_URL} target="_blank" rel="noopener noreferrer" class="btn preset-filled-primary-500">
			{m.outdated_openPlay()}
		</a>
	{/if}
	<button type="button" class="btn {fromStore ? 'preset-tonal' : 'preset-filled-primary-500'}" onclick={reload}>
		{fromStore ? m.maintenance_retry() : m.outdated_update()}
	</button>
</BlockingScreen>
