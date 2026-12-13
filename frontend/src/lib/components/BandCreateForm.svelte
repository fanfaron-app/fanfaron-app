<script lang="ts">
import { Capacitor } from '@capacitor/core';
import { ChevronDown } from '@lucide/svelte';
import { Switch } from '@skeletonlabs/skeleton-svelte';
import { createQuery } from '@tanstack/svelte-query';
import {
    formatPrice,
    paysHere,
    pricesOptions,
    pricesSet,
    subscriptionHref,
} from '#lib/billing.ts';
import AvatarDropzone from '#lib/components/AvatarDropzone.svelte';
import InstrumentCheckList from '#lib/components/InstrumentCheckList.svelte';
import InstrumentCheckRow from '#lib/components/InstrumentCheckRow.svelte';
import InstrumentPickerField from '#lib/components/InstrumentPickerField.svelte';
import { readApiError } from '#lib/errors.ts';
import {
    defaultFeatureFlags,
    FEATURE_TOGGLE_FIELDS,
    featureLabel,
} from '#lib/features.ts';
import { MAX_EDGE } from '#lib/image-downscale.ts';
import {
    DEFAULT_INSTRUMENT_KINDS,
    INSTRUMENT_KINDS,
} from '#lib/instruments.ts';
import { blockedOffline, offlineGuard } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { auth, currentUser } from '#lib/stores/auth.ts';
import { configState } from '#lib/stores/config.svelte.ts';
import { apiUpload } from '#lib/upload.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { goto } from '$app/navigation';

interface Props {
    // Optional cancel target; omitted during onboarding (nothing to go back to).
    cancelHref?: string | null;
    // Wrap the fields in a card. Off inside a detail pane, which already frames.
    boxed?: boolean;
}

let { cancelHref = null, boxed = true }: Props = $props();

let name = $state('');
let tagline = $state('');
let logoFile: File | null = $state(null);
let logoPreview: string | null = $state(null);
let creating = $state(false);
let error = $state('');

const logoUpload = new UploadTracker();

// What the band will cost, said before it is created. Only on the website:
// the native apps say nothing of payment. Nothing while no price is set.
const pricesQuery = createQuery(() => ({
    ...pricesOptions(),
    enabled: paysHere(),
}));
const pricing = $derived.by(() => {
    const prices = pricesQuery.data;
    if (!pricesSet(prices)) return null;
    return m.createBand_pricing({
        months: prices.free_months,
        monthly: formatPrice(prices.monthly_cents),
        yearly: formatPrice(prices.yearly_cents),
    });
});

const features = $state(defaultFeatureFlags());
const sections = FEATURE_TOGGLE_FIELDS.map((f) => ({
    ...f,
    label: featureLabel(f.key),
}));

const selectedInstruments = $state<Record<string, boolean>>(
    Object.fromEntries(
        INSTRUMENT_KINDS.map((kind) => [
            kind,
            DEFAULT_INSTRUMENT_KINDS.includes(kind),
        ]),
    ),
);

// Features and instruments are collapsed by default (only the name matters up
// front); the header count keeps them discoverable while decluttering.
let showFeatures = $state(false);
let showInstruments = $state(false);
const enabledFeatureCount = $derived(
    Object.values(features).filter(Boolean).length,
);
const selectedInstrumentCount = $derived(
    INSTRUMENT_KINDS.filter((k) => selectedInstruments[k]).length,
);

// The instrument the creator plays, among those checked. The band has no
// instrument ids yet, so the kind is the id.
let myInstrument = $state('');
const myInstrumentChoices = $derived(
    INSTRUMENT_KINDS.filter((k) => selectedInstruments[k]).map((kind) => ({
        id: kind,
        kind,
    })),
);

/** Check or uncheck an instrument. Unchecking the creator's instrument
 *  clears the choice. */
function selectInstrument(kind: string, checked: boolean) {
    selectedInstruments[kind] = checked;
    if (!checked && myInstrument === kind) myInstrument = '';
}

function selectLogo(file: File) {
    if (logoPreview) URL.revokeObjectURL(logoPreview);
    logoFile = file;
    logoPreview = URL.createObjectURL(file);
}

function clearLogo() {
    if (logoPreview) URL.revokeObjectURL(logoPreview);
    logoFile = null;
    logoPreview = null;
}

/** The whole band in one multipart body, logo included, so that both are
 * created together or not at all. */
function creationForm(trimmedName: string): FormData {
    const form = new FormData();
    form.append('name', trimmedName);
    const trimmedTagline = tagline.trim();
    if (trimmedTagline) form.append('tagline', trimmedTagline);
    for (const [key, enabled] of Object.entries(features)) {
        form.append(key, String(enabled));
    }
    for (const kind of INSTRUMENT_KINDS) {
        if (selectedInstruments[kind]) form.append('instruments', kind);
    }
    form.append('primary_instrument', myInstrument);
    if (logoFile) form.append('logo', logoFile);
    return form;
}

async function handleCreate() {
    if (blockedOffline()) return;
    const trimmed = name.trim();
    if (!trimmed || !myInstrument) return;
    error = '';
    creating = true;
    if (logoFile) logoUpload.start();
    try {
        const response = await apiUpload(
            '/api/fanfares',
            creationForm(trimmed),
            // Progress only means something for the logo; without one the
            // tracker was never started.
            { onProgress: logoFile ? logoUpload.report : undefined },
        );
        if (!response.ok) {
            error = await readApiError(response, m.createBand_failed);
            return;
        }
        const data = await response.json();
        await auth.check(true);
        // Land on the invite screen (the highest-value next step), not the empty feed.
        goto(`/fanfare/${data.slug}/settings/members/invite?onboarding=1`);
    } catch {
        error = m.common_connectionError();
    } finally {
        logoUpload.reset();
        creating = false;
    }
}

// One band without cover at a time: the form says so instead of failing on
// submit, for a page reached by its URL or from the history.
const blockingBand = $derived($currentUser?.band_creation_blocked_by ?? null);
</script>

{#if error}
	<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
{/if}

{#if blockingBand}
	<div class="space-y-6">
		<p class="card preset-tonal p-4 text-sm" role="status">
			{Capacitor.isNativePlatform()
				? m.createBand_blockedNative({ band: blockingBand.name })
				: m.createBand_blockedWeb({ band: blockingBand.name })}
		</p>
		<!-- The way out, as the page's main action: subscribe the band that
		     holds the account back. Only on the website, where payment may be
		     mentioned. -->
		{#if paysHere() && configState.billingLaunched}
			<a class="btn preset-filled-primary-500 w-full" href={subscriptionHref(blockingBand.slug)}>{m.subscription_manage()}</a>
		{/if}
	</div>
{:else}
<form onsubmit={(e) => { e.preventDefault(); handleCreate(); }}>
	<div class="{boxed ? 'card preset-outlined-surface-200-800 p-6 ' : ''}space-y-5">
		<!-- Name -->
		<div class="space-y-1">
			<label for="band-name" class="text-sm font-semibold">{m.createBand_nameLabel()}</label>
			<!-- svelte-ignore a11y_autofocus -->
			<input
				id="band-name"
				type="text"
				bind:value={name}
				placeholder={m.createBand_namePlaceholder()}
				class="input"
				maxlength={200}
				enterkeyhint="done"
				autofocus
				disabled={creating}
			/>
		</div>

		<!-- Tagline -->
		<div class="space-y-1">
			<label for="band-tagline" class="text-sm font-semibold">{m.settings_tagline()}</label>
			<input
				id="band-tagline"
				type="text"
				bind:value={tagline}
				placeholder={m.settings_taglinePlaceholder()}
				class="input"
				maxlength={200}
				enterkeyhint="done"
				disabled={creating}
			/>
		</div>

		<!-- Logo -->
		<div class="flex flex-col items-center gap-2">
			<span class="text-sm font-semibold">{m.settings_logo()}</span>
			<AvatarDropzone
				src={logoPreview}
				alt={m.settings_logo()}
				size="w-20 h-20"
				removeLabel={m.settings_removeLogo()}
				imageMaxEdge={MAX_EDGE.logo}
				kind="logo"
				tracker={logoUpload}
				disabled={creating}
				onFile={selectLogo}
				onRemove={clearLogo}
			/>
		</div>

		<!-- Features (collapsed by default) -->
		<div class="border-t border-surface-200-800 pt-5">
			<button
				type="button"
				class="w-full flex items-center justify-between gap-3"
				aria-expanded={showFeatures}
				onclick={() => (showFeatures = !showFeatures)}
			>
				<span class="text-sm font-semibold" role="heading" aria-level="2">{m.createBand_features()}</span>
				<span class="flex items-center gap-2 text-sm text-surface-500">
					{m.createBand_featuresCount({ count: enabledFeatureCount })}
					<ChevronDown size={16} class={showFeatures ? 'rotate-180' : ''} />
				</span>
			</button>
			{#if showFeatures}
				<div class="space-y-3 pt-4">
					<p class="text-sm text-surface-500">{m.settings_sectionsHint()}</p>
					{#each sections as { key, label, dep } (key)}
						{@const locked = dep ? !features[dep] : false}
						<Switch
							checked={features[key]}
							disabled={locked || creating}
							onCheckedChange={(e) => { features[key] = e.checked; }}
							class="flex items-center justify-between gap-3 {dep ? 'ml-6' : ''}"
						>
							<Switch.Label class="text-sm">{label}</Switch.Label>
							<Switch.Control>
								<Switch.Thumb />
							</Switch.Control>
							<Switch.HiddenInput />
						</Switch>
					{/each}
				</div>
			{/if}
		</div>

		<!-- Instruments (collapsed by default) -->
		<div class="border-t border-surface-200-800 pt-5">
			<button
				type="button"
				class="w-full flex items-center justify-between gap-3"
				aria-expanded={showInstruments}
				onclick={() => (showInstruments = !showInstruments)}
			>
				<span class="text-sm font-semibold" role="heading" aria-level="2">{m.createBand_instruments()}</span>
				<span class="flex items-center gap-2 text-sm text-surface-500">
					{m.createBand_instrumentsCount({ count: selectedInstrumentCount })}
					<ChevronDown size={16} class={showInstruments ? 'rotate-180' : ''} />
				</span>
			</button>
			{#if showInstruments}
				<div class="space-y-3 pt-4">
					<p class="text-sm text-surface-500">{m.createBand_instrumentsHint()}</p>
					<InstrumentCheckList>
						{#each INSTRUMENT_KINDS as kind (kind)}
							<InstrumentCheckRow
								{kind}
								checked={selectedInstruments[kind]}
								disabled={creating}
								onchange={(checked) => selectInstrument(kind, checked)}
							/>
						{/each}
					</InstrumentCheckList>
				</div>
			{/if}
			<!-- After the instruments, since it lists the checked ones. It stays
			     visible when they are collapsed. With none checked, the field
			     is off and the hint says why. -->
			<div class="space-y-1.5 pt-4">
				<InstrumentPickerField
					label={m.dashboard_instrumentLegend()}
					instruments={myInstrumentChoices}
					value={myInstrument}
					required
					disabled={creating || myInstrumentChoices.length === 0}
					describedby={myInstrumentChoices.length === 0 ? 'band-instrument-hint' : undefined}
					onpick={(kind) => { myInstrument = kind; }}
				/>
				{#if myInstrumentChoices.length === 0}
					<p id="band-instrument-hint" class="text-xs text-error-600-400">{m.apiError_instrumentRequired()}</p>
				{/if}
			</div>
		</div>

		<!-- Actions, with what the band will cost -->
		<div class="space-y-3 border-t border-surface-200-800 pt-5">
			{#if pricing}
				<p class="text-sm text-surface-600-400">{pricing}</p>
			{/if}
			<div class="flex gap-3">
				{#if cancelHref}
					<a href={cancelHref} class="btn preset-tonal">{m.common_cancel()}</a>
				{/if}
				<button
					use:offlineGuard
					type="submit"
					class="btn preset-filled-primary-500 flex-1"
					disabled={creating || !name.trim() || !myInstrument}
				>
					{creating ? m.createBand_creating() : m.createBand_submit()}
				</button>
			</div>
		</div>
	</div>
</form>
{/if}
