<script lang="ts">
import DOMPurify from 'dompurify';
import { renderUserText } from '#lib/markdown.ts';
import { openMemberPeek } from '#lib/member-peek.svelte.ts';
import { citation } from '#lib/rich-text.ts';
import { configState } from '#lib/stores/config.svelte.ts';

interface Props {
    content: string;
    class?: string;
}

const { content, class: className = '' }: Props = $props();

// DOMPurify drops target outright — it predates the browsers applying
// noopener to target="_blank" on their own, and it has no way to tell that the
// renderer always pairs the two. Allowing it back is what keeps an outbound
// link from swallowing the app in the mobile webview.
const html = $derived(
    DOMPurify.sanitize(
        renderUserText(content, configState.defaultPhoneCountry),
        {
            ADD_ATTR: ['target'],
        },
    ),
);

/** A cited musician opens their card, as their name does elsewhere, rather
 *  than the members page. */
function showMember(event: MouseEvent): void {
    // A click asking for a new tab or a download keeps its usual meaning.
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey)
        return;
    const link = (event.target as Element).closest('a[data-cite="member"]');
    if (!link) return;
    const cited = citation(link.getAttribute('href') ?? '');
    if (!cited) return;
    event.preventDefault();
    openMemberPeek(cited.band, {
        musicianId: cited.id,
        name: link.textContent ?? '',
    });
}
</script>

<!-- The click lands on a link, which the keyboard reaches and activates. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="markdown {className}" onclick={showMember}>
	{@html html}
</div>

<style>
	/* A blank line between two paragraphs reads as more than a line break. */
	.markdown :global(p) {
		margin: 0.75em 0;
	}
	/* A list most often follows the line that announces it ("Pieces:"):
	   it stays close to it. With or without a blank line between them, the
	   HTML is the same. */
	.markdown :global(p:has(+ :is(ul, ol))) {
		margin-bottom: 0.25em;
	}
	.markdown :global(p:first-child) {
		margin-top: 0;
	}
	.markdown :global(p:last-child) {
		margin-bottom: 0;
	}
	/* Tailwind's reset gives headings the size of the text: without these, a
	   "# Title" line reads as a plain line that lost its "#". */
	.markdown :global(:is(h1, h2, h3, h4, h5, h6)) {
		margin: 0.75em 0 0.25em;
		font-weight: 600;
		line-height: 1.3;
	}
	.markdown :global(:is(h1, h2, h3, h4, h5, h6):first-child) {
		margin-top: 0;
	}
	.markdown :global(h1) {
		font-size: 1.25em;
	}
	.markdown :global(h2) {
		font-size: 1.125em;
	}
	.markdown :global(strong) {
		font-weight: 600;
	}
	.markdown :global(a) {
		text-decoration: underline;
		/* A pasted URL is longer than a phone screen and would otherwise push
		   the whole card sideways. */
		overflow-wrap: anywhere;
	}
	.markdown :global(a:hover) {
		color: var(--color-primary-500);
	}
	.markdown :global(a:active) {
		color: var(--color-primary-600);
	}
	/* A piece, a setlist or an event cited with "#": a pill with the icon of
	   its kind. Inline rather than a flex box, so a long name still wraps. */
	.markdown :global(a[data-cite]) {
		padding: 0.1em 0.55em;
		border-radius: 999px;
		background: var(--color-primary-50-950);
		color: var(--color-primary-950-50);
		font-weight: 500;
		text-decoration: none;
		overflow-wrap: normal;
		box-decoration-break: clone;
		-webkit-box-decoration-break: clone;
	}
	.markdown :global(a[data-cite]:hover) {
		background: var(--color-primary-100-900);
		color: var(--color-primary-950-50);
	}
	/* The icon is drawn in the left padding of an inline box that holds a
	   word joiner, which keeps it on the line of the first word. An
	   inline-block icon would let the line break right after it.
	   The color only fills a square the size of the icon: the box is as tall
	   as the line, and some Safari versions do not hide what lies outside the
	   mask image, which showed as bars above and below the icon. Safari also
	   reads only some of the unprefixed mask properties, hence -webkit-mask. */
	.markdown :global(a[data-cite])::before {
		content: '\2060';
		padding-left: 0.85em;
		margin-right: 0.3em;
		background: linear-gradient(currentColor, currentColor) left center /
			0.85em 0.85em no-repeat;
		-webkit-mask: var(--cite-icon) left center / 0.85em 0.85em no-repeat;
		mask: var(--cite-icon) left center / 0.85em 0.85em no-repeat;
	}
	.markdown :global(a[data-cite='piece']) {
		--cite-icon: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M9 18V5l12-2v13'/%3E%3Ccircle cx='6' cy='18' r='3'/%3E%3Ccircle cx='18' cy='16' r='3'/%3E%3C/svg%3E");
	}
	.markdown :global(a[data-cite='setlist']) {
		--cite-icon: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M16 5H3'/%3E%3Cpath d='M11 12H3'/%3E%3Cpath d='M11 19H3'/%3E%3Cpath d='M21 16V5'/%3E%3Ccircle cx='18' cy='16' r='3'/%3E%3C/svg%3E");
	}
	.markdown :global(a[data-cite='event']) {
		--cite-icon: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M8 2v4'/%3E%3Cpath d='M16 2v4'/%3E%3Crect width='18' height='18' x='3' y='4' rx='2'/%3E%3Cpath d='M3 10h18'/%3E%3C/svg%3E");
	}
	.markdown :global(a[data-cite='member']) {
		--cite-icon: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2'/%3E%3Ccircle cx='12' cy='7' r='4'/%3E%3C/svg%3E");
	}
	.markdown :global(ul),
	.markdown :global(ol) {
		padding-left: 1.25em;
		margin: 0.25em 0;
	}
	.markdown :global(ul) {
		list-style: disc;
	}
	.markdown :global(ol) {
		list-style: decimal;
	}
	.markdown :global(blockquote) {
		border-left: 3px solid var(--color-surface-400);
		padding-left: 0.75em;
		margin: 0.25em 0;
		opacity: 0.8;
	}
	.markdown :global(code) {
		font-size: 0.875em;
		background: rgba(128, 128, 128, 0.15);
		padding: 0.1em 0.3em;
		border-radius: 0.25em;
	}
	.markdown :global(pre) {
		background: rgba(128, 128, 128, 0.1);
		padding: 0.5em;
		border-radius: 0.375em;
		overflow-x: auto;
		margin: 0.25em 0;
	}
	.markdown :global(pre code) {
		background: none;
		padding: 0;
	}
</style>
