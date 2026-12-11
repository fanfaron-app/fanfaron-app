<script lang="ts">
import type { Invoicee } from '#lib/billing.ts';
import { displayLocale } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** The name and address being typed. */
    invoicee: Invoicee;
}

let { invoicee = $bindable() }: Props = $props();

// The countries of the SEPA area, where a band pays from.
const COUNTRIES = [
    'AD',
    'AT',
    'BE',
    'BG',
    'CH',
    'CY',
    'CZ',
    'DE',
    'DK',
    'EE',
    'ES',
    'FI',
    'FR',
    'GB',
    'GR',
    'HR',
    'HU',
    'IE',
    'IS',
    'IT',
    'LI',
    'LT',
    'LU',
    'LV',
    'MC',
    'MT',
    'NL',
    'NO',
    'PL',
    'PT',
    'RO',
    'SE',
    'SI',
    'SK',
    'SM',
    'VA',
];

const regionNames = $derived(
    new Intl.DisplayNames([displayLocale()], { type: 'region' }),
);
// A country saved before, outside the list, stays shown.
const codes = $derived(
    COUNTRIES.includes(invoicee.country)
        ? COUNTRIES
        : [...COUNTRIES, invoicee.country],
);
const countries = $derived(
    codes
        .map((code) => ({
            code,
            name: regionNames.of(code) ?? code,
        }))
        .sort((a, b) => a.name.localeCompare(b.name, displayLocale())),
);
</script>

<fieldset class="space-y-4">
	<legend class="text-base font-semibold mb-2">{m.invoicee_legend()}</legend>

	<div class="space-y-2" role="radiogroup" aria-label={m.invoicee_kindLegend()}>
		<span class="field-label">{m.invoicee_kindLegend()}</span>
		<div class="flex gap-2">
			{#each [['organization', m.invoicee_organization()], ['person', m.invoicee_person()]] as [kind, label] (kind)}
				<label class="flex-1 flex items-center gap-2 rounded-lg border p-3 min-h-12 text-sm cursor-pointer has-focus-visible:outline-2 has-focus-visible:outline-primary-700-300 {invoicee.customer_kind === kind ? 'border-primary-500 preset-tonal-primary' : 'border-surface-200-800'}">
					<input
						type="radio"
						name="customer_kind"
						value={kind}
						class="radio"
						checked={invoicee.customer_kind === kind}
						onchange={() => {
							invoicee.customer_kind = kind as Invoicee['customer_kind'];
							// Only the fields of the kind chosen are sent.
							if (kind === 'person') {
								invoicee.organization_number = null;
							} else {
								invoicee.given_name = null;
								invoicee.family_name = null;
							}
						}}
					/>
					{label}
				</label>
			{/each}
		</div>
	</div>

	{#if invoicee.customer_kind === 'organization'}
		<label class="label">
			<span class="field-label">{m.invoicee_name()}</span>
			<input class="input" bind:value={invoicee.name} required maxlength="200" autocomplete="organization" />
		</label>
		<label class="label">
			<span class="field-label">{m.invoicee_number()}</span>
			<input
				class="input"
				value={invoicee.organization_number ?? ''}
				oninput={(e) => { invoicee.organization_number = e.currentTarget.value || null; }}
				required
				maxlength="20"
				inputmode="text"
			/>
			<span class="text-xs text-surface-600-400">{m.invoicee_numberHint()}</span>
		</label>
	{:else}
		<!-- Mollie asks for both names, two characters at least. -->
		<div class="grid grid-cols-2 gap-2">
			<label class="label">
				<span class="field-label">{m.invoicee_givenName()}</span>
				<input
					class="input"
					value={invoicee.given_name ?? ''}
					oninput={(e) => { invoicee.given_name = e.currentTarget.value || null; }}
					required
					minlength="2"
					maxlength="100"
					autocomplete="given-name"
				/>
			</label>
			<label class="label">
				<span class="field-label">{m.invoicee_familyName()}</span>
				<input
					class="input"
					value={invoicee.family_name ?? ''}
					oninput={(e) => { invoicee.family_name = e.currentTarget.value || null; }}
					required
					minlength="2"
					maxlength="100"
					autocomplete="family-name"
				/>
			</label>
		</div>
	{/if}

	<label class="label">
		<span class="field-label">{m.invoicee_street()}</span>
		<input class="input" bind:value={invoicee.street} required maxlength="200" autocomplete="street-address" />
	</label>

	<div class="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-2">
		<label class="label">
			<span class="field-label">{m.invoicee_postalCode()}</span>
			<input class="input" bind:value={invoicee.postal_code} required maxlength="20" autocomplete="postal-code" />
		</label>
		<label class="label">
			<span class="field-label">{m.invoicee_city()}</span>
			<input class="input" bind:value={invoicee.city} required maxlength="100" autocomplete="address-level2" />
		</label>
	</div>

	<label class="label">
		<span class="field-label">{m.invoicee_country()}</span>
		<select class="select" bind:value={invoicee.country} autocomplete="country">
			{#each countries as country (country.code)}
				<option value={country.code}>{country.name}</option>
			{/each}
		</select>
	</label>
</fieldset>
