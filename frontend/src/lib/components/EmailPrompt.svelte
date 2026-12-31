<script lang="ts">
import { Capacitor } from '@capacitor/core';
import { Mail, X } from '@lucide/svelte';
import * as m from '#lib/paraglide/messages.js';
import type { Cover } from '#lib/stores/auth.ts';

interface Props {
    /** The band's name. */
    band: string;
    /** The band's slug, to remember "Later" per band. */
    slug: string;
    /** The band's cover, absent from profiles cached by an older build. */
    cover: Cover | undefined;
    /** When the band was created, absent from profiles cached by an older
     *  build. */
    createdAt: string | undefined;
}

const { band, slug, cover, createdAt }: Props = $props();

const DAY_MS = 24 * 60 * 60 * 1000;
/** How long "Later" keeps the request away. */
const QUIET_DAYS = 30;
/** How soon before the cover runs out the request cannot be put off. */
const WARNING_DAYS = 30;
/** How long a new band goes without the request, so its first steps are not
 *  crowded. */
const QUIET_START_DAYS = 30;

// Some news only comes by e-mail, so the request is always there for a board
// member with no address. It matters most when the band's cover is at stake:
// read-only, or ending within the month. Then it cannot be put off, and the
// website says the news is about the subscription.
const critical = $derived.by(() => {
    if (!cover) return false;
    if (cover.state === 'read_only') return true;
    if (cover.until === null) return false;
    return new Date(cover.until).getTime() - Date.now() < WARNING_DAYS * DAY_MS;
});

// A band in its first month is left alone. Its cover cannot be at stake yet.
const young = $derived(
    createdAt !== undefined &&
        Date.now() - new Date(createdAt).getTime() < QUIET_START_DAYS * DAY_MS,
);

// "Later" holds for this band only.
const dismissedKey = $derived(`emailPromptLater:${slug}`);

/** When the reader last put the request off here, or 0. */
function dismissedAt(key: string): number {
    try {
        return Number(localStorage.getItem(key)) || 0;
    } catch {
        return 0;
    }
}

// The key put off during this visit, for when storage is blocked. The layout
// stays mounted from one band to the next, hence the key, not a flag.
let putOffKey = $state<string | null>(null);
const dismissed = $derived(
    putOffKey === dismissedKey ||
        Date.now() - dismissedAt(dismissedKey) < QUIET_DAYS * DAY_MS,
);

/** Put the request off for a month. */
function later(): void {
    putOffKey = dismissedKey;
    try {
        localStorage.setItem(dismissedKey, String(Date.now()));
    } catch {
        // Storage blocked: the request is off for this visit only.
    }
}
</script>

{#if critical || (!young && !dismissed)}
	<section aria-labelledby="email-prompt-title" class="relative flex gap-3 px-4 py-3 {critical ? '' : 'pe-12'} border-b border-surface-200-800 bg-surface-50-950">
		<span aria-hidden="true" class="size-10 shrink-0 rounded-lg bg-primary-100-900 text-primary-800-200 flex items-center justify-center">
			<Mail size={20} />
		</span>
		<div class="space-y-2 min-w-0">
			<h2 id="email-prompt-title" class="text-sm font-semibold">{m.emailPrompt_title()}</h2>
			<p class="text-sm text-surface-700-300">
				{critical && !Capacitor.isNativePlatform()
					? m.emailPrompt_bodySubscription({ band })
					: m.emailPrompt_body({ band })}
			</p>
			<div class="flex flex-wrap gap-2">
				<a href="/settings/email" class="btn btn-sm pointer-coarse:h-10 preset-filled-primary-500">{m.emailPrompt_add()}</a>
				{#if !critical}
					<button type="button" class="btn btn-sm pointer-coarse:h-10 hover:preset-tonal" onclick={later}>{m.emailPrompt_later()}</button>
				{/if}
			</div>
		</div>
		{#if !critical}
			<button type="button" class="btn-icon btn-icon-sm absolute top-2 end-2 hover:preset-tonal" aria-label={m.common_close()} onclick={later}>
				<X size={18} aria-hidden="true" />
			</button>
		{/if}
	</section>
{/if}
