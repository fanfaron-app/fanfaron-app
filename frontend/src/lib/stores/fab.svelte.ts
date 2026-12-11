// Number of FABs currently mounted. Layouts reserve extra bottom space for the
// floating action button only while one is actually shown — a member without
// create/edit permissions sees no FAB and shouldn't get the wasted margin.
// The app is a client-only SPA, so this module-level $state is one instance.
export const fab = $state({ count: 0 });
