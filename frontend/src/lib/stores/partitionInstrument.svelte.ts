// The desk being read, kept for the session rather than per piece: swiping
// through the library follows the part the reader picked instead of snapping
// back to their favourite instrument at every tune. Holds an instrument id, so
// it means nothing outside the band it was picked in — readers validate it
// against the band's instruments before using it.
export const partitionInstrument = $state<{ id: string | null }>({ id: null });
