<script lang="ts">
import { ChevronDown, Languages } from '@lucide/svelte';
import PickerSheet from '#lib/components/PickerSheet.svelte';
import { chooseLocale } from '#lib/locale-sync.ts';
import { LOCALE_NAMES } from '#lib/locales.ts';
import * as m from '#lib/paraglide/messages.js';
import { getLocale, isLocale, locales } from '#lib/paraglide/runtime.js';
import { currentUser } from '#lib/stores/auth.ts';
import { coarsePointer } from '#lib/stores/device.ts';

// The language of the app: one button that opens the list. Picking one
// reloads the page, since the texts are read once.
const current = getLocale();

const uid = $props.id();
const labelId = `${uid}-label`;
const valueId = `${uid}-value`;

let open = $state(false);
let button: HTMLButtonElement | undefined = $state();

/** Switch to the language picked, unless it is the one shown. */
function pick(locale: string) {
    if (isLocale(locale) && locale !== current) {
        void chooseLocale(locale, $currentUser !== null);
    }
}
</script>

<!-- Read as its label then the language shown, like a picker field. -->
<span id={labelId} class="sr-only">{m.profile_language()}</span>
<button
	bind:this={button}
	type="button"
	aria-haspopup="dialog"
	aria-expanded={open}
	aria-labelledby="{labelId} {valueId}"
	onclick={() => { open = true; }}
	class="btn btn-sm gap-1.5 text-surface-700-300 hover:preset-tonal {$coarsePointer ? 'h-11' : ''}"
>
	<Languages size={16} aria-hidden="true" />
	<span id={valueId} lang={current}>{LOCALE_NAMES[current]}</span>
	<ChevronDown size={16} aria-hidden="true" class="text-surface-500" />
</button>

<PickerSheet
	bind:open
	title={m.profile_language()}
	groups={[{ items: [...locales] }]}
	value={current}
	itemId={(locale) => locale}
	itemLabel={(locale) => LOCALE_NAMES[locale]}
	onpick={pick}
	anchor={() => button ?? null}
	noSearch
>
	{#snippet item(locale)}
		<!-- Each name is written in its own language. -->
		<span lang={locale} class="text-sm">{LOCALE_NAMES[locale]}</span>
	{/snippet}
</PickerSheet>
