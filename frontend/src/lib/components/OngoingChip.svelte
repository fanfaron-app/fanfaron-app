<script lang="ts">
// The mark of an event going on, after its name: in the imminent events of the
// feed, and in both event lists, where such an event shows twice. Night blue,
// the colour of event statuses: green is for attendance.
import * as m from '#lib/paraglide/messages.js';
</script>

<span class="inline-flex shrink-0 items-center gap-1 rounded-full preset-filled-secondary-800-200 px-2 text-xs font-semibold whitespace-nowrap">
	<span class="size-1.5 rounded-full bg-primary-500" aria-hidden="true"></span>
	{m.activity_ongoing()}
</span>
