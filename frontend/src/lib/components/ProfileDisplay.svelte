<script lang="ts">
import { Moon, Sun, SunMoon } from '@lucide/svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PickerField from '#lib/components/PickerField.svelte';
import { chooseLocale } from '#lib/locale-sync.ts';
import { LOCALE_NAMES } from '#lib/locales.ts';
import * as m from '#lib/paraglide/messages.js';
import { getLocale, isLocale, locales } from '#lib/paraglide/runtime.js';
import {
    getThemeMode,
    setThemeMode,
    THEME_CHANGE,
    THEME_MODES,
    type ThemeMode,
} from '#lib/theme.ts';

// How the app looks: its language, kept by the account, and the theme of
// this device.

let themeMode = $state<ThemeMode>(getThemeMode());

const THEME_OPTIONS: Record<
    ThemeMode,
    { label: () => string; icon: typeof Sun }
> = {
    auto: { label: m.profile_themeAuto, icon: SunMoon },
    light: { label: m.profile_themeLight, icon: Sun },
    dark: { label: m.profile_themeDark, icon: Moon },
};

/** Switch the app to the language picked. The field shows the current one,
 *  so a switch that fails leaves it as it was. */
async function pickLocale(locale: string) {
    if (!isLocale(locale)) return;
    await chooseLocale(locale, true);
}

/** Show and keep the theme picked for this device. */
function pickTheme(mode: ThemeMode) {
    themeMode = mode;
    setThemeMode(mode);
}

// Another tab may pick a theme while this page is open.
$effect(() => {
    const sync = () => {
        themeMode = getThemeMode();
    };
    window.addEventListener(THEME_CHANGE, sync);
    return () => window.removeEventListener(THEME_CHANGE, sync);
});
</script>

<PageHeader title={m.profile_display()} backHref="/settings" />

<section class="space-y-6">
	<p class="text-sm text-surface-600-400">{m.profile_displayHint()}</p>

	<!-- A list, not segments: more languages are on the way. -->
	<PickerField
		label={m.profile_language()}
		title={m.profile_language()}
		groups={[{ items: [...locales] }]}
		value={getLocale()}
		onpick={pickLocale}
		itemId={(locale) => locale}
		itemLabel={(locale) => LOCALE_NAMES[locale]}
	>
		{#snippet item(locale)}
			<!-- Each name is written in its own language. -->
			<span lang={locale} class="text-sm">{LOCALE_NAMES[locale]}</span>
		{/snippet}
	</PickerField>

	<!-- Real radio inputs, hidden: the arrow keys move between them natively. -->
	<fieldset class="space-y-1">
		<legend class="text-sm font-semibold mb-1">{m.profile_theme()}</legend>
		<div class="flex">
			{#each THEME_MODES as mode, position (mode)}
				{@const option = THEME_OPTIONS[mode]}
				<label
					class="flex-1 flex items-center justify-center gap-1.5 p-2 border text-sm font-medium cursor-pointer transition-colors has-focus-visible:outline-2 has-focus-visible:outline-primary-700-300 has-focus-visible:z-10 {position === 0 ? 'rounded-l-lg' : 'border-l-0'} {position === THEME_MODES.length - 1 ? 'rounded-r-lg' : ''} {themeMode === mode ? 'bg-surface-200-800 border-surface-300-700' : 'border-surface-200-800 text-surface-600-400 hover:bg-surface-100-900'}"
				>
					<input
						type="radio"
						name="theme"
						value={mode}
						class="sr-only"
						checked={themeMode === mode}
						onchange={() => pickTheme(mode)}
					/>
					<option.icon size={16} aria-hidden="true" />{option.label()}
				</label>
			{/each}
		</div>
	</fieldset>
</section>
