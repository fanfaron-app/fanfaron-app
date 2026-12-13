<script lang="ts">
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** Who sent the invitation, when known. */
    invitedBy: string | null;
    /** A line under the duties, such as why the seat cannot be turned down. */
    note?: string;
}

const { invitedBy, note }: Props = $props();
</script>

<!-- What the seat involves, before anyone takes it. -->
<div class="space-y-2 rounded-container bg-surface-100-900 p-3 text-sm">
	<p class="font-semibold">
		{invitedBy ? m.dashboard_boardIntroFrom({ name: invitedBy }) : m.dashboard_boardIntro()}
	</p>
	<ul class="list-disc space-y-0.5 ps-5">
		<li>{m.dashboard_boardDutyManage()}</li>
		<li>{m.dashboard_boardDutyExpenses()}</li>
		<li>{m.dashboard_boardDutyContacts()}</li>
		<li>{m.dashboard_boardDutyBilling()}</li>
	</ul>
	{#if note}
		<p class="text-surface-600-400">{note}</p>
	{/if}
</div>
