<script lang="ts">
import Avatar from '#lib/components/Avatar.svelte';
import { openMemberPeek, type PeekPerson } from '#lib/member-peek.svelte.ts';

interface Props {
    /** The band the person belongs to: its real slug, never "all". */
    slug: string;
    person: PeekPerson;
}

const { slug, person }: Props = $props();
</script>

<!-- A person as one chip, avatar and name together, that opens their card.
     One target instead of an avatar and a name side by side: 40px high, and
     48px under a finger. Put chips 8px apart so the areas do not overlap. -->
<button
	type="button"
	aria-haspopup="dialog"
	class="relative touch-target inline-flex h-10 max-w-full items-center gap-2 rounded-full border border-surface-200-800 pl-1 pr-3 text-sm button-press"
	onclick={() => openMemberPeek(slug, person)}
>
	<!-- Hidden from screen readers: the name beside it says it all. -->
	<span class="shrink-0" aria-hidden="true">
		<Avatar avatar={person.avatar ?? null} name={person.name} size="sm" />
	</span>
	<span class="truncate">{person.name}</span>
</button>
