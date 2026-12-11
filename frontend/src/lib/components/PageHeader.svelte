<script lang="ts">
import type { HeaderAction, HeaderSearch } from '#lib/stores/headerActions.ts';
import { pageHeader } from '#lib/stores/pageHeader.ts';

interface Props {
    title?: string;
    titleSuffix?: string | null;
    badge?: string | null;
    subtitle?: string | null;
    actions?: HeaderAction[];
    backHref?: string | null;
    onBack?: (() => void) | null;
    search?: HeaderSearch | null;
}

let {
    title = '',
    titleSuffix = null,
    badge = null,
    subtitle = null,
    actions = [],
    backHref = null,
    onBack = null,
    search = null,
}: Props = $props();

// Declares the active page's header. No cleanup on purpose: the next page that
// mounts overwrites it wholesale, so two coexisting pages during a transition
// can't race to blank each other's header (the bug the master-detail had).
$effect(() => {
    pageHeader.set({
        title,
        titleSuffix,
        badge,
        subtitle,
        actions,
        backHref,
        onBack,
        search,
    });
});

// A step back belongs to this page: the store must not keep it once the page
// is gone, or a page without a header would call it. Only cleared if no other
// page has set its own since.
$effect(() => {
    const own = onBack;
    return () => {
        if (!own) return;
        pageHeader.update((state) =>
            state.onBack === own ? { ...state, onBack: null } : state,
        );
    };
});
</script>
