<script lang="ts">
// What a detail pane shows when its own load failed, instead of the whole app
// showing the error page.
//
// SvelteKit renders the closest `+error.svelte` above the route that threw,
// inside the layouts that loaded — so a file next to a section's `+layout.svelte`
// lands exactly where that layout renders its children, in the detail pane. The
// list, the header and the navigation stay. Without one, the only boundary is
// the root, and a piece that was never cached offline replaced the entire app
// with the error screen while the list it was sitting on was on the device all
// along.
//
// None of this can fire unless the load actually fails, which is a separate
// fix: `retryQuery` in lib/query.ts. Detail loads used to hold a retry that
// TanStack had paused, so nothing was ever thrown and no boundary anywhere was
// reached — the navigation simply never ended. Undo that and these files go
// quiet again without a test noticing.
//
// Every section's `+error.svelte` is three lines around this component, and what
// it says is LoadFailure's, shared with every list that fails the same way: the
// wording must not depend on which screen the failure happened to land on.

import LoadFailure from '#lib/components/LoadFailure.svelte';
import { refreshAll } from '$app/navigation';
import { page } from '$app/state';
</script>

<!-- refreshAll re-runs the load rather than reloading the document: a retry
     that fails again lands back in this pane, where a full reload would go
     through the root boundary and take the app with it. -->
<LoadFailure retry={() => refreshAll()} status={page.status} />
