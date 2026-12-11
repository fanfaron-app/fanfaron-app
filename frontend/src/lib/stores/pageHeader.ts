import { writable } from 'svelte/store';
import type { HeaderAction, HeaderSearch } from '#lib/stores/headerActions.ts';

/** Declarative header state for the active page, set via the <PageHeader> component. */
export interface PageHeaderState {
    title: string;
    /** Trailing half of the title, set in a lighter, smaller face — a piece's
     *  artist beside its name. Part of the heading, not a subtitle: it names
     *  the same thing, and it is the title that gives way when the line is too
     *  narrow for both. */
    titleSuffix: string | null;
    /** A short state beside the title, such as "Inactive" on a piece. */
    badge: string | null;
    subtitle: string | null;
    actions: HeaderAction[];
    backHref: string | null;
    /** Back steps within the page instead of following `backHref`, such as
     *  from the code step of a form to its first step. */
    onBack: (() => void) | null;
    /** A search the page offers from its header. */
    search: HeaderSearch | null;
}

export const pageHeader = writable<PageHeaderState>({
    title: '',
    titleSuffix: null,
    badge: null,
    subtitle: null,
    actions: [],
    backHref: null,
    onBack: null,
    search: null,
});

export type { HeaderAction };
