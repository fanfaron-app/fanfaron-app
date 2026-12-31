<script lang="ts">
import type { Snippet } from 'svelte';
import Avatar from '#lib/components/Avatar.svelte';
import { openMemberPeek, type PeekPerson } from '#lib/member-peek.svelte.ts';

interface Props {
    /** The band the person belongs to: its real slug, never "all". */
    slug: string;
    person: PeekPerson;
    class?: string;
    /** What stands beside the avatar. It gets the name to render, and must
     *  not put it in a positioned element: the tap area would shrink to it. */
    children: Snippet<[Snippet]>;
}

const { slug, person, class: extraClass = '', children }: Props = $props();
</script>

<!-- The name is the button that opens the member's card. Its press layer covers
     the avatar and the text beside it, so a tap anywhere there opens the card.
     Links stay above the layer, for the ones in a comment. -->
<div class="relative -mx-2 flex min-h-12 min-w-0 items-center gap-3 rounded-lg px-2 [&_a]:relative [&_a]:z-[1] {extraClass}">
	<!-- Hidden from screen readers: the name beside it says it all. -->
	<span class="shrink-0" aria-hidden="true">
		<Avatar avatar={person.avatar ?? null} name={person.name} size="sm" />
	</span>
	{@render children(name)}
</div>

{#snippet name()}
	<button
		type="button"
		aria-haspopup="dialog"
		class="rounded-lg text-left button-press"
		onclick={() => openMemberPeek(slug, person)}
	>{person.name}</button>
{/snippet}
