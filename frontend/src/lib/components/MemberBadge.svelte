<script lang="ts">
import * as m from '#lib/paraglide/messages.js';

interface Props {
    left?: boolean;
    board?: boolean;
    guest?: boolean;
    class?: string;
}

const {
    left = false,
    board = false,
    guest = false,
    class: extraClass = '',
}: Props = $props();

// One status per person, the most telling first. Only the board gets a
// color: the others are facts, not something to act on.
const status = $derived(
    left
        ? { label: m.musicians_left(), preset: 'preset-tonal' }
        : board
          ? { label: m.fanfare_board(), preset: 'preset-filled-secondary-500' }
          : guest
            ? { label: m.musicians_roleGuest(), preset: 'preset-tonal' }
            : null,
);
</script>

{#if status}
	<span class="badge {status.preset} text-xs {extraClass}">{status.label}</span>
{/if}
