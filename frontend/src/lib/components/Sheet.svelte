<script lang="ts">
import { X } from '@lucide/svelte';
import { Dialog, Portal } from '@skeletonlabs/skeleton-svelte';
import { type Snippet, untrack } from 'svelte';
import { holdHeight } from '#lib/actions/holdHeight.ts';
import { closeOnBack } from '#lib/close-on-back.svelte.ts';
import * as m from '#lib/paraglide/messages.js';
import { dragToClose, type Edge } from '#lib/sheet-drag.ts';

// A sheet on a phone, from the bottom edge or the top one, a centered dialog
// from `medium` up: the frame every sheet of the app shares, so they all
// close, title and scroll the same way.
//
// Built on Skeleton's Dialog, which portals out of the band layout: that layout
// carries view-transition-name, whose stacking context a plain fixed overlay
// cannot escape, so it would render under the FAB and the bottom navigation.
// The Dialog also brings the focus trap and Escape.

interface Props {
    open: boolean;
    /** The heading. Left out when the content draws its own `Dialog.Title`. */
    title?: string;
    /** A line under the title. */
    description?: string;
    /** Where the focus lands on opening. The first control otherwise, which on
     *  a phone is the drag handle. */
    initialFocusEl?: () => HTMLElement | null;
    /** `auto` follows the content. `tall` follows it up to a lower max
     *  height, and keeps its height once used: for a list that a search
     *  narrows as you type. */
    height?: 'auto' | 'tall';
    /** For a `tall` sheet: whether its list shows in full right now, loaded
     *  and not narrowed by a search. The height only holds from a use while
     *  it does. */
    fullList?: () => boolean;
    /** The dialog's width from `medium` up. */
    width?: 'sm' | 'md';
    /** Where the sheet is mounted; the body when unset. A sheet opened from a
     *  dialog goes inside it, or it would open behind it. */
    target?: HTMLElement;
    /** Whether the body scrolls as a whole. A sheet that keeps a search above
     *  a list turns it off and scrolls the list itself. */
    scroll?: boolean;
    /** Rows that run to the edges: the body then has no side padding. */
    bleed?: boolean;
    /** Runs when the sheet is closed by the handle, the cross, the backdrop,
     *  Escape or back. */
    onclose?: () => void;
    children: Snippet;
    /** A button at the end of the title's line. Needs a `title`. */
    action?: Snippet;
    /** Kept below the body, out of its scroll. */
    footer?: Snippet;
    /** The edge a phone sheet comes from: the bottom, or the top for one
     *  opened from the top app bar. */
    edge?: Edge;
}

let {
    open = $bindable(),
    title,
    description,
    initialFocusEl,
    height = 'auto',
    fullList,
    width = 'md',
    target,
    scroll = true,
    bleed = false,
    onclose,
    children,
    action,
    footer,
    edge = 'bottom',
}: Props = $props();

// The Dialog closes at once: the focus, the scroll lock and what it hides from
// screen readers are released right away. The panel stays visible while it
// slides out (app.css). `visible` follows what the screen shows: until the
// exit ends, the sheet keeps its view-transition-name and its layout.
//
// Callers often empty the sheet as they close it (`{#if picked}` inside). So
// as it closes, before the page updates, the sheet keeps a copy of its body
// and footer, scrolled where they were, and shows it until the exit ends.
// The live content stays mounted underneath, hidden.
//
// The content is only built on the first opening: a sheet that is never
// opened costs nothing, its pictures included.
let body: HTMLElement | undefined = $state();
let foot: HTMLElement | undefined = $state();
let frozenBody: Frozen | null = $state.raw(null);
let frozenFoot: Frozen | null = $state.raw(null);
let visible = $state(untrack(() => open));
let built = $state(untrack(() => open));
let wasOpen = untrack(() => open);

// The height also stays what it was while open. A sheet whose height follows
// its content, such as a list that offers a search, would otherwise change
// height as the caller empties it, while it slides out.
let openHeight = $state(untrack(() => height));
$effect.pre(() => {
    if (open) openHeight = height;
});
const shownHeight = $derived(open ? height : openHeight);

/** A copy of a part of the sheet, with where its scrollers were scrolled. */
interface Frozen {
    copy: HTMLElement;
    scrolls: { index: number; top: number; left: number }[];
    top: number;
}

/** The elements of a part that may scroll: those with an overflow class. */
const SCROLLERS = '[class*="overflow"]';

/** Copy a part of the sheet as it is now. The copy has no ids, which the
 *  live part keeps: a title's id, which the dialog is labelled by. Its fields
 *  have no names either: a copied radio button with the name of a live one
 *  would join its group and uncheck it. */
function freeze(part: HTMLElement | undefined): Frozen | null {
    if (!part) return null;
    const copy = part.cloneNode(true) as HTMLElement;
    for (const el of copy.querySelectorAll('[id]')) el.removeAttribute('id');
    for (const el of copy.querySelectorAll('[name]'))
        el.removeAttribute('name');
    const scrolls = [...part.querySelectorAll(SCROLLERS)].flatMap(
        (el, index) =>
            el.scrollTop || el.scrollLeft
                ? [{ index, top: el.scrollTop, left: el.scrollLeft }]
                : [],
    );
    return { copy, scrolls, top: part.scrollTop };
}

$effect.pre(() => {
    const isOpen = open;
    untrack(() => {
        if (isOpen) {
            frozenBody = null;
            frozenFoot = null;
            visible = true;
            built = true;
        } else if (wasOpen) {
            frozenBody = freeze(body);
            frozenFoot = freeze(foot);
        }
        wasOpen = isOpen;
    });
});

// The exit ends when the panel's transitions do. They may also be cancelled,
// or never start: the sheet closed in the frame it opened, or the user asks
// for less motion. They are read a frame later, once the Dialog has marked
// the panel closed. Reopening the sheet drops the wait.
$effect(() => {
    if (open || !visible) return;
    const panel = body?.parentElement;
    let waiting = true;
    const frame = requestAnimationFrame(async () => {
        const running = panel?.getAnimations() ?? [];
        await Promise.allSettled(running.map((a) => a.finished));
        if (!waiting) return;
        frozenBody = null;
        frozenFoot = null;
        visible = false;
    });
    return () => {
        waiting = false;
        cancelAnimationFrame(frame);
    };
});

/** Whether the sheet is on the screen: open, or leaving. */
const shown = $derived(open ? 'open' : visible ? 'leaving' : undefined);

/** Show a frozen copy in place of the live part, scrolled as it was. */
function showFrozen(node: HTMLElement, frozen: Frozen) {
    // The copy is of the part itself: its own wrapper of the live content
    // comes first, and the copy of that is what shows.
    node.append(...frozen.copy.childNodes);
    const scrollers = [...node.querySelectorAll(SCROLLERS)];
    for (const { index, top, left } of frozen.scrolls) {
        const el = scrollers[index];
        if (el) {
            el.scrollTop = top;
            el.scrollLeft = left;
        }
    }
    const part = node.parentElement;
    if (part) part.scrollTop = frozen.top;
}

/** Close the sheet from outside the Dialog: a drag, or back. */
function dismiss() {
    open = false;
    onclose?.();
}

// On a phone, the handle and the title drag the sheet back to its edge.
$effect(() => {
    const panel = body?.parentElement;
    if (!panel) return;
    return dragToClose(panel, () => edge, dismiss);
});

// Back closes the sheet rather than leaving the page under it.
closeOnBack(() => open, dismiss);
</script>

<!-- On a phone the drag handle is a way out, so it is a real button, as
     Material 3 asks: reachable by keyboard and switch control, and with an
     accessible name. It sits on the free edge of the sheet. A tap closes the
     sheet, and so does a drag toward the edge. A dialog has no handle: it gets a
     cross. -->
{#snippet handle()}
	<Dialog.CloseTrigger data-sheet-grab class="relative touch-target medium:hidden self-center shrink-0 h-6 w-16 grid place-items-center rounded-full" aria-label={m.common_close()}>
		<span class="w-10 h-1 rounded-full bg-surface-400"></span>
	</Dialog.CloseTrigger>
{/snippet}

<Dialog
	{open}
	{initialFocusEl}
	onOpenChange={(details) => {
		open = details.open;
		if (!details.open) onclose?.();
	}}
>
	<Portal {target}>
		<Dialog.Backdrop class="sheet-scrim vt-sheet-backdrop fixed inset-0 z-50 bg-surface-950/60" data-visible={shown} />
		<Dialog.Positioner data-visible={shown} class="vt-sheet fixed inset-0 z-50 flex {edge === 'top' ? 'items-start' : 'items-end'} medium:items-center justify-center medium:p-4">
			<Dialog.Content
				{@attach holdHeight(open, shownHeight === 'tall', fullList)}
				data-edge={edge}
				inert={!open}
				class="sheet-panel card relative bg-surface-100-900 shadow-xl w-full {width === 'sm' ? 'medium:max-w-sm' : 'medium:max-w-md'} {edge === 'top' ? 'rounded-t-none pt-[var(--sai-top)] medium:pt-0' : 'rounded-b-none pb-[var(--sai-bottom)] medium:pb-0'} medium:rounded-lg flex flex-col {shownHeight === 'tall' ? 'max-h-[min(var(--held-height,70vh),70vh)] min-h-[min(var(--held-height,0px),70vh)] medium:max-h-[min(var(--held-height,36rem),36rem,80vh)] medium:min-h-[min(var(--held-height,0px),36rem,80vh)]' : 'max-h-[85vh] medium:max-h-[80vh]'}"
			>
				{#if edge === 'bottom'}
					{@render handle()}
				{/if}
				<Dialog.CloseTrigger class="hidden medium:inline-flex btn-icon preset-tonal absolute top-3 right-3 z-10" aria-label={m.common_close()}>
					<X size={20} />
				</Dialog.CloseTrigger>
				{#if title}
					<!-- With an action, the line is centered on the cross. -->
					<div data-sheet-grab class="flex shrink-0 select-none items-center gap-2 px-4 {edge === 'top' ? 'pt-4' : ''} {action ? 'medium:pt-4' : 'medium:pt-5'} medium:pr-16">
						<div class="min-w-0 flex-1 space-y-0.5">
							<!-- Skeleton renders the title as a div; a dialog's title is a
							     heading, and screen readers navigate by those. -->
							<Dialog.Title role="heading" aria-level={2} class="text-base font-semibold">{title}</Dialog.Title>
							{#if description}
								<Dialog.Description class="text-xs text-surface-500">{description}</Dialog.Description>
							{/if}
						</div>
						{@render action?.()}
					</div>
				{/if}
				<div bind:this={body} class="min-h-0 flex-1 flex flex-col pt-3 {footer ? 'pb-2' : 'pb-4'} {scroll ? 'overflow-y-auto scrollbar-hint' : ''} {bleed ? '' : 'px-4'} {title ? '' : 'medium:pt-5'}">
					<div class={frozenBody ? 'hidden' : 'contents'}>
						{#if built}
							{@render children()}
						{/if}
					</div>
					{#if frozenBody}
						<div class="contents" use:showFrozen={frozenBody}></div>
					{/if}
				</div>
				{#if footer}
					<!-- A line between a list scrolling under it and the button. -->
					<div bind:this={foot} class="shrink-0 border-t border-surface-200-800 px-4 pt-3 pb-4">
						<div class={frozenFoot ? 'hidden' : 'contents'}>
							{#if built}
								{@render footer()}
							{/if}
						</div>
						{#if frozenFoot}
							<div class="contents" use:showFrozen={frozenFoot}></div>
						{/if}
					</div>
				{/if}
				{#if edge === 'top'}
					{@render handle()}
				{/if}
			</Dialog.Content>
		</Dialog.Positioner>
	</Portal>
</Dialog>
