<script lang="ts">
import { Wrench } from '@lucide/svelte';
import BlockingScreen from '#lib/components/BlockingScreen.svelte';
import * as m from '#lib/paraglide/messages.js';

// Shown when the backend reports maintenance mode. Reload re-hits the API: once
// maintenance is lifted, the app comes back on its own.

/** Load the app again. */
function retry() {
    location.reload();
}
</script>

<BlockingScreen icon={Wrench} title={m.maintenance_title()} body={m.maintenance_body()}>
	<button type="button" class="btn preset-filled-primary-500" onclick={retry}>
		{m.maintenance_retry()}
	</button>
</BlockingScreen>
