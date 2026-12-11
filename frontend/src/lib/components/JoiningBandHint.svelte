<script lang="ts">
import { invitationBand } from '#lib/invitation.ts';
import * as m from '#lib/paraglide/messages.js';

// Read once: the invitation does not change while the step is on screen.
const band = invitationBand();
</script>

<!-- Says, on the sign-in steps, which band the invitation link leads to. -->
{#if band}
	<p class="text-sm font-semibold text-primary-800-200">{m.join_forBand({ band: band.name })}</p>
{/if}
