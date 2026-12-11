// Whether the navigation in flight already shows its destination. A swipe has
// slid the neighbour to fill the viewport before it commits, and holds it there
// until the load resolves, so the page looks final while the router is still
// working — a progress bar over it reads as a stall rather than as progress.
export const navProgress = $state({ silent: false });
