<script lang="ts">
import { Check, Plus } from '@lucide/svelte';
import { hasNavRail } from '#lib/breakpoints.ts';
import Avatar from '#lib/components/Avatar.svelte';
import OrganizerChip from '#lib/components/OrganizerChip.svelte';
import Sheet from '#lib/components/Sheet.svelte';
import * as m from '#lib/paraglide/messages.js';
import type { Arranger } from '#lib/pieces.ts';
import { foldText } from '#lib/search.ts';

// Who arranged a piece: members of the band, or anyone else by name. One line
// of chips and an Add button; the button opens a sheet that searches the
// members and offers whatever was typed as a name when no member matches.

interface MemberOption {
    id: string;
    name: string;
    avatar: string | null;
}

interface Props {
    value: Arranger[];
    /** Members offered by the sheet. A credited member who is not in here —
     *  because they left the band — still shows as a chip and can be removed. */
    members: MemberOption[];
}

let { value = $bindable(), members }: Props = $props();
const uid = $props.id();

const chosenIds = $derived(
    value.map((a) => a.musician_id).filter((id) => id !== null),
);

/** A credit as it reads right now.
 *
 * A member's name and avatar come off the roster rather than the stored entry,
 * so the chip is right the moment the list lands — the new-piece form starts
 * with the author credited and nothing else to go on. The stored name is the
 * fallback, which is what a member who has left the band is left with. */
function display(arranger: Arranger): { name: string; avatar: string | null } {
    const member = arranger.musician_id
        ? members.find((mus) => mus.id === arranger.musician_id)
        : undefined;
    return member ?? arranger;
}

let open = $state(false);
let query = $state('');
let searchInput = $state<HTMLInputElement | null>(null);
let list = $state<HTMLUListElement | null>(null);

// The search takes the focus only beside a nav rail, as in PickerSheet: on a
// phone it would bring up a keyboard that hides the members to pick from.
const initialFocusEl = () => (hasNavRail() ? searchInput : list);

const folded = $derived(foldText(query.trim()));
const matches = $derived(
    folded
        ? members.filter((mus) => foldText(mus.name).includes(folded))
        : members,
);
// A typed name is offered as a credit of its own unless it already is one, or
// is a member's: that member is in the list right below.
const offerName = $derived(
    folded !== '' &&
        !members.some((mus) => foldText(mus.name) === folded) &&
        !value.some((a) => foldText(a.name) === folded),
);

/** Open the sheet on a blank search. */
function openSheet() {
    query = '';
    open = true;
}

function toggleMember(id: string) {
    const member = members.find((mus) => mus.id === id);
    if (!member) return;
    value = chosenIds.includes(id)
        ? value.filter((a) => a.musician_id !== id)
        : [...value, { musician_id: id, name: member.name, avatar: null }];
}

/** Credit what was typed as a name, and close: that is all it was opened for. */
function addName() {
    const name = query.trim();
    if (!name) return;
    value = [...value, { musician_id: null, name, avatar: null }];
    open = false;
}

/** Enter adds what the search points at: the typed name, or the one member
 *  it found, if not credited yet. It never removes a credit. */
function onSearchKey(event: KeyboardEvent) {
    // Enter would also submit the surrounding form, which is never meant here.
    if (event.key !== 'Enter') return;
    event.preventDefault();
    if (offerName) addName();
    else if (matches.length === 1 && !chosenIds.includes(matches[0].id))
        toggleMember(matches[0].id);
}
</script>

<div class="space-y-1">
	<span id="{uid}-label" class="field-label">{m.partitions_arrangers()}</span>
	<div role="group" aria-labelledby="{uid}-label" class="flex flex-wrap items-center gap-2 pointer-coarse:gap-y-4">
		{#each value as arranger, index (arranger.musician_id ?? `name:${arranger.name}`)}
			{@const shown = display(arranger)}
			<OrganizerChip
				name={shown.name}
				avatar={shown.avatar}
				onremove={() => { value = value.filter((_, i) => i !== index); }}
			/>
		{/each}
		<button
			type="button"
			aria-haspopup="dialog"
			aria-label={m.partitions_arrangerAdd()}
			class="relative touch-target inline-flex h-8 items-center gap-1 rounded-full border border-surface-300-700 pl-2 pr-3 text-sm hover:preset-tonal"
			onclick={openSheet}
		>
			<Plus size={16} />
			{m.common_add()}
		</button>
	</div>
</div>

<!-- The band has at least one member: none means they are loading. -->
<Sheet bind:open title={m.partitions_arrangerAdd()} height="tall" fullList={() => members.length > 0 && query === ''} scroll={false} {initialFocusEl}>
	<input
		bind:this={searchInput}
		bind:value={query}
		type="search"
		maxlength="200"
		class="input shrink-0"
		aria-label={m.partitions_arrangerSearch()}
		placeholder={m.partitions_arrangerSearch()}
		onkeydown={onSearchKey}
	/>
	<ul bind:this={list} tabindex="-1" class="min-h-0 flex-1 overflow-y-auto scrollbar-hint -mx-1 mt-2 focus:outline-none">
		{#if offerName}
			<li>
				<button type="button" onclick={addName} class="row-press relative flex w-full items-center gap-3 rounded-lg px-1 py-2 text-left">
					<span class="grid size-8 shrink-0 place-items-center rounded-full preset-tonal-primary" aria-hidden="true"><Plus size={16} /></span>
					<span class="min-w-0">
						<span class="block truncate text-sm">{m.partitions_arrangerAddFree({ name: query.trim() })}</span>
						<span class="block text-xs text-surface-500">{m.partitions_arrangerFreeHint()}</span>
					</span>
				</button>
			</li>
		{/if}
		{#each matches as mus (mus.id)}
			{@const chosen = chosenIds.includes(mus.id)}
			<li>
				<button type="button" aria-pressed={chosen} onclick={() => toggleMember(mus.id)} class="row-press relative flex w-full items-center gap-3 rounded-lg px-1 py-2 text-left">
					<!-- Hidden from screen readers: the text beside it gives the
					     row its name already. -->
					<span aria-hidden="true" class="contents"><Avatar avatar={mus.avatar} name={mus.name} size="sm" /></span>
					<span class="min-w-0 flex-1 truncate text-sm">{mus.name}</span>
					{#if chosen}
						<Check size={20} class="shrink-0 text-primary-800-200" />
					{/if}
				</button>
			</li>
		{/each}
	</ul>
	{#snippet footer()}
		<button type="button" class="btn preset-filled-primary-500 w-full" onclick={() => { open = false; }}>{m.common_done()}</button>
	{/snippet}
</Sheet>
