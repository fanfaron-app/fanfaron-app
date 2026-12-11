// Whether the full-screen sheet-music viewer (a top-layer <dialog>) is open.
// The detail pane behind it reads this to suspend its own neighbor
// pre-rendering: those previews are invisible under the opaque backdrop, so
// rendering them while the viewer is open is pure waste.
export const partitionViewer = $state({ open: false });
