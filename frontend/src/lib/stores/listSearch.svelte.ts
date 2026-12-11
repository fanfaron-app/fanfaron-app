import { Archive } from '@lucide/svelte';
import { debounce } from '#lib/debounce.ts';
import type { HeaderAction, HeaderSearch } from '#lib/stores/headerActions.ts';

/** How long typing pauses before the list searches. */
const SEARCH_DELAY_MS = 250;

/** The words of a list search, read when shown so they follow the language. */
interface ListSearchLabels {
    /** The accessible label of the magnifier and the field. */
    search: () => string;
    /** Shown in the empty field. */
    placeholder: () => string;
    /** The label of the toggle for the inactive items. */
    showInactive: () => string;
}

/**
 * The search of a list, and its toggle for the inactive items. Both live in
 * the header, apart from the list, so they are kept here. The list starts
 * them afresh on each visit.
 */
export class ListSearch implements HeaderSearch {
    open = $state(false);
    /** What is typed in the field. */
    text = $state('');
    /** What the list searches for: the text once typing pauses. */
    query = $state('');
    showInactive = $state(false);

    #labels: ListSearchLabels;
    #search = debounce(() => {
        this.query = this.text.trim();
    }, SEARCH_DELAY_MS);
    #focusBack = false;

    constructor(labels: ListSearchLabels) {
        this.#labels = labels;
    }

    /** The accessible label of the magnifier and the field. */
    get label(): string {
        return this.#labels.search();
    }

    /** Shown in the empty field. */
    get placeholder(): string {
        return this.#labels.placeholder();
    }

    /** Open the field. */
    start(): void {
        this.open = true;
    }

    /** Take what is typed; the list searches once typing pauses. */
    input(text: string): void {
        this.text = text;
        this.#search();
    }

    /** Close the search: the list shows every item again, and the
     *  magnifier gets the focus back. */
    stop(): void {
        this.#search.cancel();
        this.#focusBack = this.open;
        this.open = false;
        this.text = '';
        this.query = '';
    }

    /** Whether the magnifier takes the focus back, once. */
    takeFocusBack(): boolean {
        const back = this.#focusBack;
        this.#focusBack = false;
        return back;
    }

    /** Start afresh, with the inactive items hidden unless asked for. */
    reset(showInactive = false): void {
        this.stop();
        this.#focusBack = false;
        this.showInactive = showInactive;
    }

    /** The header toggle that brings the inactive items back into the list.
     *  It only reads, so it stays usable offline. */
    inactiveToggle(): HeaderAction {
        return {
            icon: Archive,
            label: this.#labels.showInactive(),
            onclick: () => {
                this.showInactive = !this.showInactive;
            },
            pressed: this.showInactive,
            offlineSafe: true,
        };
    }
}
