<script lang="ts">
import { formatEventDay } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** The day the mark stands for. */
    day: Date;
    /** Back to today, as the agenda opens. */
    onclick: () => void;
}

const { day, onclick }: Props = $props();

const label = $derived(
    m.events_todayMark({
        date: formatEventDay(day.toISOString(), false, {
            weekday: 'short',
            month: 'short',
            day: 'numeric',
        }),
    }),
);
</script>

<!-- The Today mark, between the events over and the others. Its pill goes
     back to today. The pill is 32px tall; its touch area reaches 48px. -->
<div class="flex items-center gap-2 py-2">
	<span class="h-0.5 flex-1 bg-primary-500" aria-hidden="true"></span>
	<button
		type="button"
		class="btn btn-sm relative min-h-8 rounded-full px-3 text-xs font-bold preset-filled-primary-500 after:absolute after:inset-x-0 after:-inset-y-2 after:content-['']"
		{onclick}
	>
		{label}
	</button>
	<span class="h-0.5 flex-1 bg-primary-500" aria-hidden="true"></span>
</div>
