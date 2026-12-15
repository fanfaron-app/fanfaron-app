<script lang="ts">
import { Capacitor } from '@capacitor/core';
import { accountIdentifier } from '#lib/account.ts';
import { reserveFooter } from '#lib/actions/reserveFooter.ts';
import LanguageSwitch from '#lib/components/LanguageSwitch.svelte';
import PendingSpinner from '#lib/components/PendingSpinner.svelte';
import * as m from '#lib/paraglide/messages.js';
import { auth, currentUser } from '#lib/stores/auth.ts';

const identifier = $derived(
    $currentUser ? accountIdentifier($currentUser) : '',
);

/** Whether the logout is on its way: the button waits, and a second tap does
 *  nothing. */
let leaving = $state(false);

/** Log out, once. */
async function logOut() {
    if (leaving) return;
    leaving = true;
    try {
        await auth.logout();
    } finally {
        leaving = false;
    }
}
</script>

<!-- The way out while there is no navigation to reach the profile. Someone who
     signed in with the wrong account sees it here, and can leave. A browser
     picks the language here too, for the same reason. The native app follows
     the phone's language. -->
<footer use:reserveFooter class="flex flex-wrap items-center justify-center gap-x-3 gap-y-2 px-4 pt-4 pb-[calc(1rem+var(--sai-bottom-max))] text-sm text-surface-700-300">
	{#if identifier}
		<span class="min-w-0 wrap-anywhere">{m.account_signedInAs({ identifier })}</span>
	{/if}
	<button type="button" class="btn btn-sm preset-tonal" aria-busy={leaving || undefined} onclick={logOut}>
		<PendingSpinner pending={leaving} size={16}>{m.common_logout()}</PendingSpinner>
	</button>
	{#if !Capacitor.isNativePlatform()}
		<div class="basis-full flex justify-center">
			<LanguageSwitch />
		</div>
	{/if}
</footer>
