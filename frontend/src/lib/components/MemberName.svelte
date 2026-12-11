<script lang="ts">
import { openMemberPeek, type PeekPerson } from '#lib/member-peek.svelte.ts';

interface Props {
    /** The band the person belongs to: its real slug, never "all". */
    slug: string;
    person: PeekPerson;
}

const { slug, person }: Props = $props();
</script>

<!-- The name opens the member's card, like the avatar beside it. -->
<button
	type="button"
	aria-haspopup="dialog"
	class="text-left hover:text-primary-800-200 active:text-primary-900-100 transition-colors"
	onclick={() => openMemberPeek(slug, person)}
>{person.name}</button>
