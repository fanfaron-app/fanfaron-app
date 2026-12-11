<script lang="ts">
import { createQuery } from '@tanstack/svelte-query';
import Avatar from '#lib/components/Avatar.svelte';
import PickerField from '#lib/components/PickerField.svelte';
import * as m from '#lib/paraglide/messages.js';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import { currentUser } from '#lib/stores/auth.ts';

interface Props {
    /** The band the claim belongs to. */
    slug: string;
    /** The board member filling the form. "Myself" stands for them. */
    selfId: string;
    /** The musician chosen, or empty for "Myself". */
    value: string;
    /** A musician to keep in the list even if they left the band: the one an
     *  existing claim is already for. */
    keepId?: string;
    /** Their name, shown while the roster loads or if it fails, rather than
     *  "Myself". */
    keepName?: string;
    onpick: (id: string) => void;
}

const { slug, selfId, value, keepId, keepName, onpick }: Props = $props();

interface MusicianOption {
    id: string;
    name: string;
    avatar: string | null;
}

// Same key as the members master, so the roster is fetched once.
const musiciansQuery = createQuery(() => musiciansOptions(slug));
const roster: MusicianOption[] = $derived(
    (musiciansQuery.data ?? [])
        .filter(
            (mus) =>
                (mus.id === keepId || !mus.has_left) &&
                !mus.is_pending &&
                // The first row already stands for the current user, so listing
                // them again by name offers the same choice twice.
                mus.id !== selfId,
        )
        .map((mus) => ({
            id: mus.id,
            name: mus.user_name,
            avatar: mus.avatar,
        })),
);
// The claim's own musician is always an option, so the field never falls back
// to "Myself" for a claim that belongs to somebody else.
const musicians: MusicianOption[] = $derived(
    keepId && keepId !== selfId && !roster.some((mus) => mus.id === keepId)
        ? [{ id: keepId, name: keepName ?? '', avatar: null }, ...roster]
        : roster,
);

// "Myself" carries the empty id the forms already mean by it, and sits in its
// own unlabelled group so it stays above the roster whatever the search does.
const groups = $derived([
    {
        items: [
            {
                id: '',
                name: m.expenses_myself(),
                avatar: $currentUser?.avatar ?? null,
            },
        ],
    },
    { label: m.fanfare_navMembers(), items: musicians },
]);
</script>

<!-- Whom the band pays the claim back to. Only the board chooses: a member's
     claims are their own. -->
<PickerField
	label={m.expenses_musician()}
	title={m.expenses_musicianTitle()}
	{groups}
	{value}
	placeholder={m.expenses_myself()}
	itemId={(mus) => mus.id}
	itemLabel={(mus) => mus.name}
	{onpick}
>
	{#snippet item(mus)}
		<span class="flex items-center gap-3">
			<Avatar avatar={mus.avatar} name={mus.name} size="sm" />
			<span class="truncate text-sm">{mus.name}</span>
		</span>
	{/snippet}
</PickerField>
