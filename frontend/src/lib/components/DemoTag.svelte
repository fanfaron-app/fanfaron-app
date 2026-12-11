<script lang="ts">
import * as m from '#lib/paraglide/messages.js';

interface Props {
    class?: string;
}

const { class: className = '' }: Props = $props();
</script>

<!-- Marks the demo band wherever the bands are listed. -->
<span class="badge preset-filled-secondary-500 px-1.5 py-0 text-[10px] leading-4 uppercase tracking-wide {className}">{m.demo_tag()}</span>
