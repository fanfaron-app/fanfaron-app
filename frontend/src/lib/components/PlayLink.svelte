<script lang="ts">
import { Play } from '@lucide/svelte';
import * as m from '#lib/paraglide/messages.js';

// The play button at the end of a setlist row or a tune row. It sits beside
// the row's own link, not in it: the row opens, this reads full-screen. The row
// leaves room for it on its right. A tonal disc, as the other buttons in lists,
// but 40px rather than 48px: it fits the shortest row.
interface Props {
    href: string;
    /** What it plays, for its accessible name. */
    name: string;
}

const { href, name }: Props = $props();
</script>

<a
	{href}
	aria-label={m.setlists_playNamed({ name })}
	class="play-link absolute right-1.5 top-1/2 -translate-y-1/2 grid size-10 place-items-center rounded-full bg-primary-500/20 text-primary-800-200 button-press"
>
	<Play size={18} />
</a>

<style>
    /* On a touch screen, the tap area grows past the 40px disc: 48px wide, as
       MD3 asks, and 44px tall, the height of the shortest row, so that it
       stays inside the row and off its neighbours. With a mouse, the disc
       alone takes the click and the row keeps the rest. ::after is the press
       layer of button-press. */
    @media (pointer: coarse) {
        .play-link::before {
            content: '';
            position: absolute;
            inset: -2px -4px;
        }
    }
</style>
