<script lang="ts">
import { Check, Gift, Receipt } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import { formatPrice, pricesOptions } from '#lib/billing.ts';
import PublicFooter from '#lib/components/PublicFooter.svelte';
import PublicPageHeader from '#lib/components/PublicPageHeader.svelte';
import { formatDay } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';

const pricesQuery = createQuery(() => pricesOptions());
const prices = $derived(pricesQuery.data);

// Each rhythm shows once its price is set: none is before the team enters
// them in the backoffice.
const rates = $derived(
    prices
        ? [
              { label: m.pricing_monthly(), cents: prices.monthly_cents },
              { label: m.pricing_yearly(), cents: prices.yearly_cents },
          ].filter((rate) => rate.cents !== null)
        : [],
);

const points = [
    m.pricing_perBand,
    m.pricing_storage,
    m.pricing_methods,
    m.pricing_cancel,
    m.pricing_readOnly,
    m.pricing_export,
    m.pricing_payMore,
];
</script>

<svelte:head>
	<title>{m.pricing_title()}</title>
</svelte:head>

<div class="min-h-dvh bg-surface-50-950">
	<PublicPageHeader title={m.pricing_heading()} />

	<main class="container mx-auto max-w-3xl p-4 pb-12 space-y-6">
		{#if pricesQuery.isError}
			<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{m.pricing_failed()}</div>
		{:else if !prices}
			<div class="skeleton-delayed space-y-4" aria-hidden="true">
				<div class="h-28 rounded-xl bg-surface-100-900 animate-pulse"></div>
				<div class="h-24 rounded-xl bg-surface-100-900 animate-pulse"></div>
			</div>
		{:else}
			<section class="card preset-tonal-primary p-5 flex items-start gap-4">
				<Gift size={28} aria-hidden="true" class="shrink-0" />
				<div class="space-y-1">
					<h2 class="text-xl font-bold">{m.pricing_freeMonths({ months: prices.free_months })}</h2>
					<p class="text-sm">{m.pricing_freeMonthsBody()}</p>
				</div>
			</section>

			{#if rates.length > 0}
				<section class="space-y-3" aria-labelledby="pricing-then">
					<h2 id="pricing-then" class="text-base font-semibold">{m.pricing_then()}</h2>
					<ul class="grid grid-cols-2 gap-3">
						{#each rates as rate (rate.label)}
							<li class="card preset-outlined-surface-200-800 p-4 space-y-1">
								<p class="text-sm text-surface-600-400">{rate.label}</p>
								<p class="text-2xl font-bold">{formatPrice(rate.cents ?? 0)}</p>
							</li>
						{/each}
					</ul>
				</section>
			{/if}

			{#if prices.opens_on}
				<p class="card preset-tonal p-4 text-sm" role="note">
					{m.pricing_opens({ date: formatDay(prices.opens_on, true) })}
				</p>
			{/if}

			<ul class="space-y-3 text-sm">
				{#each points as point (point)}
					<li class="flex items-start gap-3">
						<Check size={20} aria-hidden="true" class="shrink-0 text-primary-800-200" />
						<span>{point()}</span>
					</li>
				{/each}
			</ul>

			<p class="text-xs text-surface-600-400">{m.pricing_vat()}</p>

			<a href="/sales-terms" class="btn preset-tonal w-full">
				<Receipt size={18} aria-hidden="true" />
				{m.about_salesTerms()}
			</a>
		{/if}
	</main>
</div>

<PublicFooter pricing={false} />
