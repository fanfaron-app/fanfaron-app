<script lang="ts">
// The column headers of a card of claims, in the page's claim grid.
import { CLAIM_ROW } from '#lib/claim-grid.ts';
import * as m from '#lib/paraglide/messages.js';
</script>

<div aria-hidden="true" class="{CLAIM_ROW} text-xs font-semibold uppercase tracking-wide text-surface-400">
	<!-- Narrow, the title has its own line and the first column holds the
	     spent amount: "Claim" only heads a wide table. -->
	<span class="hidden @min-[35rem]:block">{m.expenses_claimColumn()}</span>
	<span>{m.expenses_spent()}</span>
	<span class="@min-[35rem]:hidden"></span>
	<span>{m.expenses_reimbursedAmount()}</span>
</div>
