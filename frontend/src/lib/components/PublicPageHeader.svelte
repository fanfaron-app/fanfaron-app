<script lang="ts">
import { ArrowLeft } from '@lucide/svelte';
import * as m from '#lib/paraglide/messages.js';
import { afterNavigate, goto } from '$app/navigation';

interface Props {
    title: string;
}

const { title }: Props = $props();

// The entry below this page is an app page only when a link or goto of the
// app opened it. Opened from a search result or a new tab, back would leave
// the app or do nothing: the button goes to the home page instead.
let openedInApp = $state(false);
afterNavigate(({ from, type }) => {
    openedInApp = !!from && (type === 'link' || type === 'goto');
});

// An anchor link (/terms#moderation) scrolls its section below this sticky
// header: the scroll padding of app.css reads --header-height.
let headerHeight = $state(0);
$effect(() => {
    if (headerHeight > 0) {
        document.documentElement.style.setProperty(
            '--header-height',
            `${headerHeight}px`,
        );
    }
});

/** Back to the page that opened this one, else to the home page. */
function back() {
    if (openedInApp) history.back();
    else goto('/');
}
</script>

<!-- The header of the pages seen without an account: About, Terms, Privacy,
     Legal notice. -->
<header bind:clientHeight={headerHeight} class="public-page-header safe-bleed-x sticky top-0 z-30 bg-surface-50-950 border-b border-surface-200-800 py-3">
	<div class="flex items-center gap-3 max-w-3xl mx-auto px-4">
		<button
			type="button"
			class="shrink-0 p-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors"
			aria-label={m.common_back()}
			onclick={back}
		>
			<ArrowLeft size={24} />
		</button>
		<h1 class="text-lg font-bold truncate">{title}</h1>
	</div>
</header>

<style>
	/* Under the status bar: the header's background reaches the top edge. */
	.public-page-header {
		margin-top: calc(-1 * var(--sai-top));
		padding-top: calc(0.75rem + var(--sai-top));
	}
</style>
