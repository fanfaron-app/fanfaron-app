import { writable } from 'svelte/store';

// True while the currently-scoped band is in its deletion grace period. Its
// section pages are blocked, so the nav hides their links (the band switcher and
// profile stay, and reactivation lives in the blocked page itself).
export const bandBlocked = writable(false);
