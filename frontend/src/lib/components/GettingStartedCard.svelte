<script lang="ts">
import { Check, ChevronRight, Compass, X } from '@lucide/svelte';
import { Progress } from '@skeletonlabs/skeleton-svelte';
import { useQueryClient } from '@tanstack/svelte-query';
import { apiFetch } from '#lib/api.ts';
import { demoBand, demoHref, tryOpenDemo } from '#lib/demo.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import type {
    GettingStarted,
    GettingStartedStep,
} from '#lib/queries/getting-started.ts';
import { qk } from '#lib/query.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import { toaster } from '#lib/toast.ts';

interface Props {
    slug: string;
    card: GettingStarted;
    /** Where it shows: on top of the feed on a phone, in the empty detail
     *  pane, or on a page of its own, reached from the navigation. */
    place: 'feed' | 'pane' | 'page';
}

const { slug, card, place }: Props = $props();

const queryClient = useQueryClient();
const demo = $derived(demoBand($userFanfares));
const done = $derived(card.steps.filter((s) => s.done).length);
let opening = $state(false);

/** What a step says and where it leads: the form while it is to do, the list
 *  once done. The invitations lead to the invite page either way. */
function view(step: GettingStartedStep): {
    title: string;
    text: string;
    href: string;
} {
    const band = `/fanfare/${slug}`;
    switch (step.key) {
        case 'invite':
            return {
                title: m.gettingStarted_invite(),
                text: step.done
                    ? m.gettingStarted_invited({ count: card.invited })
                    : m.gettingStarted_inviteText(),
                href: `${band}/settings/members/invite`,
            };
        case 'event':
            return {
                title: m.gettingStarted_event(),
                text: m.gettingStarted_eventText(),
                href: step.done ? `${band}/events` : `${band}/events/new`,
            };
        case 'sheet_music':
            return {
                title: m.gettingStarted_sheetMusic(),
                text: m.gettingStarted_sheetMusicText(),
                href: step.done
                    ? `${band}/partitions`
                    : `${band}/partitions/new`,
            };
        case 'announcement':
            return {
                title: m.gettingStarted_announcement(),
                text: m.gettingStarted_announcementText(),
                href: step.done
                    ? `${band}/announcements`
                    : `${band}/announcements/new`,
            };
    }
}

/** Hide the card for this board member. */
async function close() {
    if (blockedOffline()) return;
    const response = await apiFetch(
        `/api/fanfare/${slug}/getting-started/close`,
        { method: 'POST' },
    ).catch(() => null);
    if (!response?.ok) {
        toaster.error({ description: m.common_connectionError() });
        return;
    }
    queryClient.setQueryData<GettingStarted | null>(
        qk.gettingStarted(slug),
        (old) => old && { ...old, closed: true },
    );
}

/** Open the demo band, building it the first time. */
async function exploreDemo() {
    if (blockedOffline()) return;
    opening = true;
    const error = await tryOpenDemo();
    opening = false;
    if (error) toaster.error({ description: error });
}
</script>

<!-- The first steps of a new band, for its board. On a phone it tops the
     feed, where the introduction would push the feed down: it shows on the
     wider pane and on the page only. The page has the title in its header,
     and nothing to close: closing only takes the card off the feed. -->
<section aria-label={m.gettingStarted_title()} class="card preset-outlined-surface-200-800 overflow-hidden">
	<div class="flex items-start gap-2 p-4 large:p-6 pb-2 large:pb-2">
		<div class="flex-1 min-w-0 space-y-2">
			{#if place !== 'page'}
				<h2 class="text-lg font-semibold">{m.gettingStarted_title()}</h2>
			{/if}
			{#if place !== 'feed'}
				<p class="text-sm text-surface-600-400">{m.gettingStarted_intro()}</p>
			{/if}
			<Progress
				value={done}
				max={card.steps.length}
				translations={{ value: ({ value, max }) => m.gettingStarted_progress({ done: value ?? 0, total: max }) }}
				class="flex flex-row items-center gap-3 w-full"
			>
				<!-- The bar's label carries the count; the text beside it shows it.
				     ValueText would show a percentage. -->
				<Progress.Track class="h-1.5 w-full flex-1 overflow-hidden rounded-full bg-surface-200-800">
					<Progress.Range class="h-full rounded-full bg-primary-500 transition-[width] duration-200 ease-out" />
				</Progress.Track>
				<span aria-hidden="true" class="text-xs text-surface-600-400 shrink-0">
					{m.gettingStarted_progress({ done, total: card.steps.length })}
				</span>
			</Progress>
		</div>
		{#if place !== 'page'}
			<button type="button" class="btn-icon hover:preset-tonal shrink-0 -mt-1 -mr-1" aria-label={m.gettingStarted_close()} onclick={close}>
				<X size={20} aria-hidden="true" />
			</button>
		{/if}
	</div>

	<ol>
		{#each card.steps as step (step.key)}
			{@const v = view(step)}
			<li>
				<a href={v.href} class="relative flex items-center gap-4 min-h-14 px-4 large:px-6 py-2 row-press hover:bg-surface-100-900 transition-colors">
					{#if step.done}
						<span class="size-7 shrink-0 rounded-full bg-secondary-500 text-white flex items-center justify-center" aria-hidden="true">
							<Check size={16} strokeWidth={3} />
						</span>
					{:else}
						<span class="size-7 shrink-0 rounded-full border-2 border-surface-400-600" aria-hidden="true"></span>
					{/if}
					<span class="flex-1 min-w-0">
						<span class="block {step.done ? 'text-surface-600-400' : 'font-semibold'}">
							{v.title}{#if step.done}<span class="sr-only"> ({m.gettingStarted_done()})</span>{/if}
						</span>
						<span class="block text-sm text-surface-600-400">{v.text}</span>
					</span>
					<ChevronRight size={18} aria-hidden="true" class="shrink-0 text-surface-400" />
				</a>
			</li>
		{/each}
	</ol>

	<p class="mt-2 border-t border-surface-200-800 px-4 large:px-6 py-3 flex items-center gap-2 text-sm text-surface-600-400">
		<Compass size={18} aria-hidden="true" class="shrink-0 text-secondary-700-300" />
		<span>
			<!-- Underlined: within a sentence, its colour alone would not tell it
			     apart (WCAG 1.4.1). -->
			{m.gettingStarted_demoPrompt()}
			{#if demo}
				<a href={demoHref(demo.slug)} class="anchor font-medium underline">{m.gettingStarted_demo()}</a>
			{:else}
				<button type="button" class="anchor font-medium underline" disabled={opening} onclick={exploreDemo}>
					{opening ? m.demo_opening() : m.gettingStarted_demo()}
				</button>
			{/if}
		</span>
	</p>
</section>
