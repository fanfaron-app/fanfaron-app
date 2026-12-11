<script lang="ts">
import { GripVertical } from '@lucide/svelte';
import { dragHandle } from 'svelte-dnd-action';
import { translateDndAria } from '#lib/dnd-aria.ts';
import * as m from '#lib/paraglide/messages.js';

// The grip of a row in a list sorted by drag and drop. Only the grip starts a
// drag: the rest of the row scrolls the page under a finger. The list uses
// `dragHandleZone`. The grip is also a button: Enter or Space picks the row
// up, the arrows move it.
//
// The list itself gets `zoneTabIndex: -1`. It counts as disabled until a grip
// is pressed, so a screen reader that reached it would say it cannot be
// reordered. The grips are the way in.
interface Props {
    /** The row it moves, for its accessible name. */
    name: string;
    /** The icon size, in px. */
    size?: number;
}

const { name, size = 18 }: Props = $props();

// Every sorted list uses this grip, so the library speaks the app's language
// before any row is moved. This does nothing while the language is the same.
translateDndAria();
</script>

<!-- surface-500, not lighter: the grip is now a control, and needs a 3:1
     contrast (WCAG 1.4.11). -->
<span use:dragHandle aria-label={m.common_moveNamed({ name })} class="drag-handle relative shrink-0 size-6 grid place-items-center rounded-md text-surface-500 touch-none">
	<GripVertical {size} />
</span>

<style>
    /* On a touch screen, the grip takes a 48px wide, 42px tall tap area.
       42px is the height of the shortest row, so the area stays off the rows
       around it. It grows 8px to the right, the gap to the next element, so
       it does not cover the row's link. The rest goes to the left, into the
       page margin. */
    @media (pointer: coarse) {
        .drag-handle::after {
            content: '';
            position: absolute;
            inset: -9px -8px -9px -16px;
        }
    }
</style>
