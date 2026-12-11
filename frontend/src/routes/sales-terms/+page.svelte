<script lang="ts">
import PublicFooter from '#lib/components/PublicFooter.svelte';
import PublicPageHeader from '#lib/components/PublicPageHeader.svelte';
import * as m from '#lib/paraglide/messages.js';
import { PUBLISHER, telHref } from '#lib/publisher.ts';

// The articles refer to each other by number, so their order is part of the
// text.
const articles = [
    {
        title: m.sales_terms_seller_title,
        body: () =>
            m.sales_terms_seller_body({
                ...PUBLISHER,
                tel: telHref(PUBLISHER.phone),
            }),
    },
    { title: m.sales_terms_purpose_title, body: m.sales_terms_purpose_body },
    { title: m.sales_terms_customer_title, body: m.sales_terms_customer_body },
    { title: m.sales_terms_free_title, body: m.sales_terms_free_body },
    { title: m.sales_terms_price_title, body: m.sales_terms_price_body },
    { title: m.sales_terms_order_title, body: m.sales_terms_order_body },
    { title: m.sales_terms_term_title, body: m.sales_terms_term_body },
    { title: m.sales_terms_payment_title, body: m.sales_terms_payment_body },
    { title: m.sales_terms_invoices_title, body: m.sales_terms_invoices_body },
    { title: m.sales_terms_failed_title, body: m.sales_terms_failed_body },
    { title: m.sales_terms_cancel_title, body: m.sales_terms_cancel_body },
    { title: m.sales_terms_readonly_title, body: m.sales_terms_readonly_body },
    {
        title: m.sales_terms_refund_title,
        body: () => m.sales_terms_refund_body({ email: PUBLISHER.email }),
    },
    {
        title: m.sales_terms_liability_title,
        body: m.sales_terms_liability_body,
    },
    { title: m.sales_terms_privacy_title, body: m.sales_terms_privacy_body },
    { title: m.sales_terms_changes_title, body: m.sales_terms_changes_body },
    {
        title: m.sales_terms_mediation_title,
        body: () => m.sales_terms_mediation_body({ email: PUBLISHER.email }),
    },
    { title: m.sales_terms_law_title, body: m.sales_terms_law_body },
];

// The model withdrawal form the law asks for (annex to R. 221-1), after the
// numbered articles.
const annex = {
    title: m.sales_terms_form_title,
    body: () => m.sales_terms_form_body(PUBLISHER),
};

// Article L. 215-4 of the Code de la consommation asks for these articles in
// full. They stay in French in every language: the French text prevails.
const codeArticles = [
    {
        number: 'L. 215-1',
        paragraphs: [
            "Pour les contrats de prestations de services conclus pour une durée déterminée avec une clause de reconduction tacite, le professionnel prestataire de services informe le consommateur par écrit, par lettre nominative ou courrier électronique dédiés, au plus tôt trois mois et au plus tard un mois avant le terme de la période autorisant le rejet de la reconduction, de la possibilité de ne pas reconduire le contrat qu'il a conclu avec une clause de reconduction tacite. Cette information, délivrée dans des termes clairs et compréhensibles, mentionne, dans un encadré apparent, la date limite de non-reconduction.",
            'Lorsque cette information ne lui a pas été adressée conformément aux dispositions du premier alinéa, le consommateur peut mettre gratuitement un terme au contrat, à tout moment à compter de la date de reconduction.',
            "Les avances effectuées après la dernière date de reconduction ou, s'agissant des contrats à durée indéterminée, après la date de transformation du contrat initial à durée déterminée, sont dans ce cas remboursées dans un délai de trente jours à compter de la date de résiliation, déduction faite des sommes correspondant, jusqu'à celle-ci, à l'exécution du contrat.",
            "Les dispositions du présent article s'appliquent sans préjudice de celles qui soumettent légalement certains contrats à des règles particulières en ce qui concerne l'information du consommateur.",
            "Par exception au premier alinéa du présent article, pour les contrats de fourniture de service de télévision au sens de l'article 2 de la loi n° 86-1067 du 30 septembre 1986 relative à la liberté de communication et pour les contrats de fourniture de services de médias audiovisuels à la demande, le consommateur peut mettre gratuitement un terme au contrat, à tout moment à compter de la première reconduction, dès lors qu'il change de domicile ou que son foyer fiscal évolue.",
        ],
    },
    {
        number: 'L. 215-1-1',
        paragraphs: [
            "Lorsqu'un contrat a été conclu par voie électronique ou a été conclu par un autre moyen et que le professionnel, au jour de la résiliation par le consommateur, offre au consommateur la possibilité de conclure des contrats par voie électronique, la résiliation est rendue possible selon cette modalité.",
            "A cet effet, le professionnel met à la disposition du consommateur une fonctionnalité gratuite permettant d'accomplir, par voie électronique, la notification et les démarches nécessaires à la résiliation du contrat. Lorsque le consommateur notifie la résiliation du contrat, le professionnel lui confirme la réception de la notification et l'informe, sur un support durable et dans des délais raisonnables, de la date à laquelle le contrat prend fin et des effets de la résiliation.",
            "Un décret fixe notamment les modalités techniques de nature à garantir une identification du consommateur et un accès facile, direct et permanent à la fonctionnalité mentionnée au deuxième alinéa, telles que ses modalités de présentation et d'utilisation. Il détermine les informations devant être fournies par le consommateur.",
        ],
    },
    {
        number: 'L. 215-2',
        paragraphs: [
            "Les dispositions du présent chapitre, à l'exception de l'article L. 215-1-1, ne sont pas applicables aux exploitants des services d'eau potable et d'assainissement.",
        ],
    },
    {
        number: 'L. 215-3',
        paragraphs: [
            'Les dispositions du présent chapitre sont également applicables aux contrats conclus entre des professionnels et des non-professionnels.',
        ],
    },
    {
        number: 'L. 241-3',
        paragraphs: [
            "Lorsque le professionnel n'a pas procédé au remboursement dans les conditions prévues à l'article L. 215-1, les sommes dues sont productives d'intérêts au taux légal.",
        ],
    },
];

type Block = { text: string } | { items: string[] };

/** Split a message into paragraphs and lists. Blocks are separated by a blank
 *  line, and a block whose lines all start with "- " is a list. */
function blocks(body: string): Block[] {
    return body.split('\n\n').map((block) => {
        const lines = block.split('\n');
        return lines.every((line) => line.startsWith('- '))
            ? { items: lines.map((line) => line.slice(2)) }
            : { text: block };
    });
}
</script>

{#snippet body(text: string)}
	{#each blocks(text) as block}
		{#if 'items' in block}
			<ul class="list-disc pl-5 space-y-1">
				{#each block.items as item}
					<li>{@html item}</li>
				{/each}
			</ul>
		{:else}
			<p>{@html block.text}</p>
		{/if}
	{/each}
{/snippet}

<svelte:head>
	<title>{m.sales_terms_title()}</title>
</svelte:head>

<div class="min-h-dvh bg-surface-50-950">
	<PublicPageHeader title={m.sales_terms_heading()} />

	<main class="container mx-auto max-w-3xl p-4 pb-12 space-y-6 text-sm text-surface-600-400 leading-relaxed [&_a]:underline [&_a]:font-medium">
		<p>{m.sales_terms_intro()}</p>

		{#each articles as article, i (article.title)}
			<section class="space-y-2">
				<h2 class="text-base font-semibold text-surface-950-50">{i + 1}. {article.title()}</h2>
				{@render body(article.body())}
			</section>
		{/each}

		<section class="space-y-2">
			<h2 class="text-base font-semibold text-surface-950-50">{annex.title()}</h2>
			{@render body(annex.body())}
		</section>

		<section class="space-y-2">
			<h2 class="text-base font-semibold text-surface-950-50">{m.sales_terms_code_title()}</h2>
			<p>{m.sales_terms_code_intro()}</p>
			<div lang="fr" class="space-y-2">
				{#each codeArticles as article (article.number)}
					<h3 class="font-semibold text-surface-950-50">Article {article.number}</h3>
					{#each article.paragraphs as paragraph}
						<p>{paragraph}</p>
					{/each}
				{/each}
			</div>
		</section>

		<p class="text-xs text-surface-400 pt-4">{m.sales_terms_updated()}</p>
	</main>
</div>

<PublicFooter />
