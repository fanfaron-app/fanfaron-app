import type { LucideIcon } from '@lucide/svelte';

/** Action button displayed in the page header app bar. */
export interface HeaderAction {
    icon: LucideIcon;
    label: string;
    /** Gets the click, whose button a menu can open under. */
    onclick?: (event: MouseEvent) => void;
    href?: string;
    /** Force mobile visibility, overriding the onclick-shows/href-hides default. */
    primary?: boolean;
    /** Keep the action usable offline. Header actions overwhelmingly create or
     *  edit something, so the default is to block them; set this on the few that
     *  only read — opening a downloaded part, sharing a link, going to another
     *  page that may well be cached. */
    offlineSafe?: boolean;
    /** Needs the server but changes nothing of the band, so a read-only band
     *  keeps it: only being offline blocks it, as the server allows it. */
    allowedWhenReadOnly?: boolean;
    /** A toggle: whether it is on. Shown pressed, and announced so. */
    pressed?: boolean;
    /** A count on the icon, such as the filters in use. None at zero. */
    badge?: number;
    /** Opens a dialog: announced so. */
    opensDialog?: boolean;
    /** Its action is under way: the icon turns into a spinner once the wait
     *  shows, and a second tap does nothing. */
    pending?: boolean;
}

/**
 * A search the header opens in place of its title (MD3 search view): a
 * magnifier among the actions, then a field with a way out. The screen
 * that searches holds the text.
 */
export interface HeaderSearch {
    readonly open: boolean;
    readonly text: string;
    /** The accessible label of the magnifier and the field. */
    readonly label: string;
    /** Shown in the empty field. */
    readonly placeholder: string;
    /** Open the field. */
    start(): void;
    /** Take what is typed. */
    input(text: string): void;
    /** Close the field and drop what was typed. */
    stop(): void;
    /** Whether the magnifier takes the focus back, once: the field was just
     *  closed while it had it. */
    takeFocusBack(): boolean;
}
