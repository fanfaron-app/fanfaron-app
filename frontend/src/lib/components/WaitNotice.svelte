<script lang="ts">
import { untrack } from 'svelte';
import * as m from '#lib/paraglide/messages.js';
import { formatWait } from '#lib/wait.svelte.ts';

interface Props {
    /** Id the field points at with aria-describedby. */
    id: string;
    /** Seconds left, counting down. */
    remaining: number;
}

const { id, remaining }: Props = $props();

// What the alert says, fixed when it appears: an alert whose text changed every
// second would be read out every second. Taken at mount rather than from the
// refusal, so a notice shown again later says what is left then.
const announced = untrack(() => formatWait(remaining));
</script>

<!-- The countdown people see is hidden from screen readers, which get the
     wait once. -->
<p {id} class="text-error-600-400 text-sm" role="alert">
	<span class="sr-only">{m.auth_tooManyRequestsWait({ wait: announced })}</span>
	<span aria-hidden="true">{m.auth_tooManyRequestsWait({ wait: formatWait(remaining) })}</span>
</p>
