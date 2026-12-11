<script lang="ts">
import BandHeader from '#lib/components/BandHeader.svelte';

// Mirrors BandHeader's (unexported) fanfare shape; a wider object (data.fanfare)
// is structurally assignable.
interface FanfareData {
    name: string;
    slug: string;
    tagline: string | null;
    logo: string | null;
}

interface Props {
    fanfare: FanfareData;
    /** Aggregated scope: [slug]/+layout renders no header, so the detail pane
     *  must provide the mobile one; in mono it must NOT (single source). */
    isAll: boolean;
    /** Back arrow on the two-pane header. The master list stays visible beside
     *  the detail there, so most sections drop it — only the routes that
     *  replace the detail with a form (new, edit) need a way back. */
    paneShowBack?: boolean;
    /** Where the two-pane back arrow leads, when not where the page's own
     *  back leads, such as an event of a group, back to the group. */
    paneBackHref?: string | null;
    previousHref?: string | null;
    nextHref?: string | null;
}

const {
    fanfare,
    isAll,
    paneShowBack = false,
    paneBackHref = null,
    previousHref = null,
    nextHref = null,
}: Props = $props();
</script>

<!-- The single-pane header has one source: in mono it comes from [slug]/+layout,
     so the detail renders it here ONLY in the aggregated scope. It covers both
     compact and medium — a rail does not change who owns the header, only two
     panes do, and then the header belongs to the pane. -->
{#if isAll}
	<div class="contents expanded:hidden">
		<BandHeader {fanfare} showBranding={false} anchored showBandName {previousHref} {nextHref} />
	</div>
{/if}
<div class="hidden expanded:block">
	<BandHeader {fanfare} showBranding={false} showBack={paneShowBack || paneBackHref != null} backHref={paneBackHref} {previousHref} {nextHref} />
</div>
