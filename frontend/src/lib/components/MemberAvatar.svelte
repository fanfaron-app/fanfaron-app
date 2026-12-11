<script lang="ts">
import Avatar from '#lib/components/Avatar.svelte';
import { openMemberPeek, type PeekPerson } from '#lib/member-peek.svelte.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** The band the person belongs to: its real slug, never "all". */
    slug: string;
    person: PeekPerson;
    size?: 'xs' | 'sm' | 'md';
    /** Set when the name beside it opens the same card: the avatar then stays
     *  out of the tab order and away from screen readers, so the card is one
     *  stop, not two. */
    besideName?: boolean;
}

const { slug, person, size = 'sm', besideName = false }: Props = $props();
</script>

<!-- The avatar opens the member's card: what they share, and their photo. -->
<button
	type="button"
	class="shrink-0 rounded-full press-instant"
	aria-label={besideName ? undefined : m.memberPeek_open({ name: person.name })}
	aria-haspopup={besideName ? undefined : 'dialog'}
	aria-hidden={besideName || undefined}
	tabindex={besideName ? -1 : undefined}
	onclick={() => openMemberPeek(slug, person)}
>
	<Avatar avatar={person.avatar ?? null} name={person.name} {size} />
</button>
