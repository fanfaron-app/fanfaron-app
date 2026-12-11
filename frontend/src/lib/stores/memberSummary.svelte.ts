// Whether the roster summary dialog is open. Module-level rather than local to
// one component because two headers open it — the mobile one lives on the list
// page, the two-pane one on the members layout — and both must drive the single
// dialog the layout mounts. The app is a client-only SPA, so this is one
// instance.
export const memberSummary = $state({ open: false });
