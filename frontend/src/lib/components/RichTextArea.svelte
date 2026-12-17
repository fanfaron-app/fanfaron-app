<script lang="ts">
import {
    Bold,
    CalendarDays,
    Italic,
    Link,
    List,
    ListMusic,
    Music,
    Smile,
    User,
} from '@lucide/svelte';
import { Popover, Portal } from '@skeletonlabs/skeleton-svelte';
import { createQuery, keepPreviousData } from '@tanstack/svelte-query';
import type { EmojiClickEvent } from 'emoji-picker-element/shared';
import { tick, untrack } from 'svelte';
import type { HTMLTextareaAttributes } from 'svelte/elements';
import { MediaQuery } from 'svelte/reactivity';
import { NAV_BAR } from '#lib/breakpoints.ts';
import { caretPosition, copyTextLayout } from '#lib/caret.ts';
import Sheet from '#lib/components/Sheet.svelte';
import { debounce } from '#lib/debounce.ts';
import {
    countEmojiUse,
    createEmojiPicker,
    type EmojiMatch,
    searchEmoji,
} from '#lib/emoji.ts';
import { eventLabel } from '#lib/eventTypes.ts';
import { formatDay } from '#lib/format.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { portal } from '#lib/portal.ts';
import type { MusicianItem } from '#lib/queries/musicians.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import { setlistsOptions } from '#lib/queries/setlists.ts';
import { apiQuery } from '#lib/query.ts';
import {
    type CitationKind,
    citationEdit,
    citationPath,
    findTrigger,
    highlight,
    insertLink,
    matches,
    type TextEdit,
    type Trigger,
    toggleList,
    toggleMark,
} from '#lib/rich-text.ts';
import { isDarkTheme } from '#lib/theme.ts';
import { page } from '$app/state';

interface Props extends Omit<HTMLTextareaAttributes, 'value' | 'id'> {
    value: string;
    id: string;
    /** The band whose pieces, setlists and events can be cited. */
    band?: string;
    /** Whether "#" and "@" cite the band's items and musicians. */
    cite?: boolean;
}

let {
    value = $bindable(''),
    id,
    band: bandProp,
    cite: citeProp = true,
    onkeydown,
    oninput,
    ...rest
}: Props = $props();

interface PieceRow {
    id: string;
    title: string;
    composer: string | null;
}

interface EventRow {
    id: string;
    name: string | null;
    event_type: string | null;
    start_date: string;
    all_day?: boolean;
}

interface Option {
    /** For an emoji, `id` is the character itself. `picker` is the last row
     *  of the emojis: it opens the picker on all of them. */
    kind: CitationKind | 'emoji' | 'picker';
    id: string;
    /** For an emoji, the character without a skin tone. */
    base?: string;
    label: string;
    detail: string;
    index: number;
}

let root: HTMLDivElement;
let field: HTMLTextAreaElement;
let dock = $state<HTMLDivElement>();
let backdrop = $state<HTMLDivElement>();

// Read on each render: a band switch keeps this page and its fields.
const band = $derived(bandProp ?? page.params.slug);
// Cited items belong to one band: the view of all bands has none to offer.
const canCite = $derived(citeProp && !!band && band !== ALL_SCOPE);
const listId = $derived(`${id}-suggestions`);
// On a phone the toolbar and the list sit above the keyboard.
const docked = new MediaQuery(NAV_BAR);

let focused = $state(false);
let trigger = $state<Trigger | null>(null);
// The "#" whose list Escape closed: it stays closed until another is typed.
let dismissed = $state<number | null>(null);
// Opened from a button, the list shows before a letter is typed, and only
// the items of that button's kind.
let forced = $state(false);
let only = $state<CitationKind | null>(null);
// The space a button wrote before its "#", taken back with it.
let spaced = false;
let active = $state(0);
// Whether the arrows moved the highlight since the last letter typed.
let navigated = $state(false);
let term = $state('');
let anchor = $state<{ top: number; left: number; above: boolean }>({
    top: 0,
    left: 0,
    above: false,
});
let keyboardInset = $state(0);
let visibleHeight = $state(0);
let toolbarIndex = $state(0);

// The emoji button opens a picker on a wide screen. On a phone, the keyboard
// has its own emoji key, and the last row of a ":" list opens the picker in a
// sheet, in place of the keyboard.
let emojiButton = $state<HTMLButtonElement>();
let pickerHost = $state<HTMLDivElement>();
let picking = $state(false);
// Where the picked emoji goes: the selection when the picker opened, since
// the focus is in the picker from then on. Opened from a ":" list, it is the
// ":" and its name.
let pickAt = { start: 0, end: 0 };
// The words the picker opens on: those of the ":", when they found emojis.
let pickerQuery = '';
// Opened from a ":" list, the picker shows under the ":", not the button.
let pickerFromList = false;
// The picker on screen, built anew at each opening.
let picker: HTMLElement | undefined;

/** Take the picker out of the page. Before the sheet of a phone closes,
 *  too: the sheet shows a copy of its content while it slides out, and a
 *  copy of the picker would fetch its data from the library's CDN. */
function dropPicker(): void {
    picker?.remove();
    picker = undefined;
}
// The <dialog> around the field, if any: the picker must open inside it, as
// the body sits under the top layer.
let pickerTarget = $state<HTMLElement>();

// The emojis found for the ":" being typed: where it is, and the name the
// emojis answer.
let emojis = $state<{ start: number; query: string; items: EmojiMatch[] }>({
    start: -1,
    query: '',
    items: [],
});

// "#" asks for pieces, setlists and events, "@" for musicians, ":" for
// emojis. A "#" or "@" worth a list: not closed with Escape, and followed by
// a letter unless a button opened it. A "#" followed by a digit is a number
// ("room #1"), not a citation, and asks the server for nothing. A ":" needs a
// letter too.
const listable = $derived(
    trigger !== null &&
        trigger.start !== dismissed &&
        (trigger.symbol === ':'
            ? /^\p{L}/u.test(trigger.query)
            : canCite && (forced || /^\p{L}/u.test(trigger.query))),
);
const wantsItems = $derived(listable && trigger?.symbol === '#');
const wantsMembers = $derived(listable && trigger?.symbol === '@');
const wantsEmojis = $derived(listable && trigger?.symbol === ':');
// Primitives, so the search runs when the ":" or its name changes, and not
// on each caret move, which makes a new trigger object.
const emojiStart = $derived(wantsEmojis ? (trigger?.start ?? null) : null);
const emojiQuery = $derived(wantsEmojis ? (trigger?.query ?? null) : null);

const pieces = createQuery(() => ({
    queryKey: ['cite', band, 'pieces', term] as const,
    queryFn: () =>
        apiQuery<{ items: PieceRow[] }>(
            `/api/fanfare/${band}/pieces?limit=6${term ? `&search=${encodeURIComponent(term)}` : ''}`,
        ),
    enabled: wantsItems,
    placeholderData: keepPreviousData,
    // One per search typed: not worth keeping on the device.
    meta: { persist: false },
}));

const setlists = createQuery(() => ({
    ...setlistsOptions(band ?? ''),
    enabled: wantsItems,
}));

const events = createQuery(() => ({
    queryKey: ['cite', band, 'events'] as const,
    queryFn: () =>
        apiQuery<{ items: EventRow[] }>(
            `/api/fanfare/${band}/events?filter=upcoming&limit=20`,
        ),
    enabled: wantsItems,
    staleTime: 60_000,
}));

// The list the Musicians page and the member card read too.
const members = createQuery(() => ({
    ...musiciansOptions(band ?? ''),
    enabled: wantsMembers,
    staleTime: 60_000,
}));

/** The name an event goes by: its own, else its type and day. */
function eventName(event: EventRow): string {
    if (event.name?.trim()) return event.name.trim();
    return `${eventLabel(event)} ${formatDay(event.start_date, event.all_day)}`;
}

const sections = $derived.by(() => {
    const query = trigger?.query ?? '';
    let index = 0;
    const number = (option: Omit<Option, 'index'>): Option => ({
        ...option,
        index: index++,
    });
    if (trigger?.symbol === ':') {
        // Nothing until the search of this ":" answers: the row to all the
        // emojis would show alone, then move down under the results.
        if (emojis.start !== trigger.start) return [];
        // The emojis of the name a letter ago stay on screen while the search
        // for this one runs: they still answer it.
        const found =
            query.startsWith(emojis.query) || emojis.query.startsWith(query)
                ? emojis.items
                : [];
        const items = found.map((emoji) =>
            number({
                kind: 'emoji',
                id: emoji.unicode,
                base: emoji.base,
                label: emoji.name,
                detail: '',
            }),
        );
        // Few people know the name of the emoji they look for: the last
        // row opens the picker, even when the name found nothing.
        items.push(
            number({
                kind: 'picker',
                id: 'picker',
                label: m.richText_allEmojis(),
                detail: '',
            }),
        );
        return [{ kind: 'emoji' as const, title: m.richText_emojis(), items }];
    }
    if (trigger?.symbol === '@') {
        // Those in the band now: not a pending invitation, not who left.
        const memberItems = (members.data ?? [])
            .filter((mu) => !mu.is_pending && !mu.has_left)
            .filter((mu) => matches(mu.user_name, query))
            .slice(0, 8)
            .map((mu) =>
                number({
                    kind: 'member',
                    id: mu.id,
                    label: mu.user_name,
                    detail: mu.primary_instrument
                        ? instrumentKindLabel(mu.primary_instrument.kind)
                        : '',
                }),
            );
        return [
            {
                kind: 'member' as const,
                title: m.richText_members(),
                items: memberItems,
            },
        ];
    }
    const setlistItems = (setlists.data ?? [])
        .filter((s) => matches(s.name, query))
        .slice(0, 4)
        .map((s) =>
            number({ kind: 'setlist', id: s.id, label: s.name, detail: '' }),
        );
    // The previous search stays on screen while the next one loads, so it is
    // filtered again with what is typed now.
    const pieceItems = (pieces.data?.items ?? [])
        .filter((p) => matches(p.title, query))
        .slice(0, 6)
        .map((p) =>
            number({
                kind: 'piece',
                id: p.id,
                label: p.title,
                detail: p.composer ?? '',
            }),
        );
    const eventItems = (events.data?.items ?? [])
        // The name only: a date would answer "#1" and turn a room number
        // into a citation.
        .filter((e) => matches(eventLabel(e), query))
        .slice(0, 4)
        .map((e) =>
            number({
                kind: 'event',
                id: e.id,
                label: eventName(e),
                detail: e.name?.trim()
                    ? formatDay(e.start_date, e.all_day)
                    : '',
            }),
        );
    return [
        {
            kind: 'setlist' as const,
            title: m.richText_setlists(),
            items: setlistItems,
        },
        {
            kind: 'piece' as const,
            title: m.richText_pieces(),
            items: pieceItems,
        },
        {
            kind: 'event' as const,
            title: m.richText_events(),
            items: eventItems,
        },
    ].filter((section) => only === null || section.kind === only);
});

const options = $derived(sections.flatMap((section) => section.items));

// A field the reader cannot change keeps its own plain text.
const coloured = $derived(!rest.disabled && !rest.readonly);

const open = $derived(focused && listable && options.length > 0);

// The list can shrink under the highlight when fresher results come in. -1 is
// no option highlighted: Enter then goes to the next line. The row to all the
// emojis is never highlighted by itself: when the word found nothing, Enter
// is a new line, not the picker.
const current = $derived.by(() => {
    if (active < 0) return -1;
    const index = Math.min(active, options.length - 1);
    return !navigated && options[index]?.kind === 'picker' ? -1 : index;
});

const CITE_BUTTONS: { kind: CitationKind; label: () => string }[] = [
    { kind: 'piece', label: m.richText_pieces },
    { kind: 'setlist', label: m.richText_setlists },
    { kind: 'event', label: m.richText_events },
    { kind: 'member', label: m.richText_members },
];

const ICONS = {
    piece: Music,
    setlist: ListMusic,
    event: CalendarDays,
    member: User,
};

/** Id of an option, for aria-activedescendant. */
function optionId(index: number): string {
    return `${listId}-${index}`;
}

/** Whether the trigger may be plain text: a ":" and one letter, as in the
 *  smiley ":D". Its list then has no option highlighted, so Enter at the end
 *  of a line still goes to the next one. */
function mayBeText(next: Trigger | null): boolean {
    return next?.symbol === ':' && [...next.query].length === 1;
}

/** Read the "#" the caret is in, after each keystroke or click. */
function refresh(): void {
    if (field.selectionStart !== field.selectionEnd) {
        trigger = null;
    } else {
        const found = findTrigger(field.value, field.selectionStart);
        // A field without citations still looks for emojis.
        const next = found && (found.symbol === ':' || canCite) ? found : null;
        if (next?.start !== trigger?.start) {
            forced = false;
            only = null;
            spaced = false;
            dismissed = null;
        }
        if (next?.query !== trigger?.query) {
            active = mayBeText(next) ? -1 : 0;
            navigated = false;
        }
        trigger = next;
    }
    if (trigger) updateTerm();
}

// Wait for a pause in the typing before asking the server again.
const updateTerm = debounce(() => {
    term = trigger?.query.trim() ?? '';
}, 150);

/** Put the list under the caret, or above it near the bottom of the screen. */
function place(): void {
    if (!trigger || docked.current) return;
    const caret = caretPosition(field, trigger.start);
    const box = field.getBoundingClientRect();
    const frame = root.getBoundingClientRect();
    const top = box.top - frame.top + caret.top;
    const above = box.top + caret.top + caret.height + 320 > innerHeight;
    const width = Math.min(320, root.clientWidth);
    anchor = {
        top: above ? top : top + caret.height,
        left: Math.max(
            0,
            Math.min(
                box.left - frame.left + caret.left,
                root.clientWidth - width,
            ),
        ),
        above,
    };
}

/** Make an edit in a way the browser's undo keeps, then select its result. */
function applyEdit(edit: TextEdit): boolean {
    // A field the reader cannot change takes no edit from the toolbar either.
    if (field.disabled || field.readOnly) return false;
    // A cut link or mark would leave broken Markdown: better no edit at all.
    const length =
        field.value.length - (edit.to - edit.from) + edit.insert.length;
    if (field.maxLength >= 0 && length > field.maxLength) return false;
    field.focus();
    field.setSelectionRange(edit.from, edit.to);
    // execCommand is deprecated, yet it is the only way to change a text
    // area that Ctrl+Z can undo. setRangeText is the fallback.
    const done = document.execCommand('insertText', false, edit.insert);
    if (!done) {
        field.setRangeText(edit.insert, edit.from, edit.to, 'end');
        field.dispatchEvent(new Event('input', { bubbles: true }));
    }
    field.setSelectionRange(edit.selectStart, edit.selectEnd);
    refresh();
    return true;
}

/** Run a toolbar action on the field's text and selection. */
function format(action: 'bold' | 'italic' | 'list' | 'link'): void {
    const state = {
        value: field.value,
        start: field.selectionStart,
        end: field.selectionEnd,
    };
    if (action === 'bold') applyEdit(toggleMark(state, '**'));
    else if (action === 'italic') applyEdit(toggleMark(state, '*'));
    else if (action === 'list') applyEdit(toggleList(state));
    else applyEdit(insertLink(state));
}

/** Write a "#" (an "@" for a musician) at the caret and open the list on the
 *  items of that kind. Selected words become what the list searches for. */
function cite(kind: CitationKind): void {
    const symbol = kind === 'member' ? '@' : '#';
    // A second click while the button's "#" is still alone takes it back; a
    // click on another button changes the list instead.
    if (
        trigger &&
        forced &&
        trigger.query === '' &&
        field.selectionStart === trigger.start + 1
    ) {
        const start = trigger.start;
        if (only === kind) {
            const from = spaced ? start - 1 : start;
            applyEdit({
                from,
                to: start + 1,
                insert: '',
                selectStart: from,
                selectEnd: from,
            });
            return;
        }
        if (
            applyEdit({
                from: start,
                to: start + 1,
                insert: symbol,
                selectStart: start + 1,
                selectEnd: start + 1,
            })
        )
            only = kind;
        return;
    }
    const at = field.selectionStart;
    const before = field.value[at - 1];
    const space = before === undefined || /[\s(]/.test(before) ? '' : ' ';
    // Only what the "#" can search for: no brackets, one space at a time.
    const words = field.value
        .slice(at, field.selectionEnd)
        .replace(/[#@[\]()]/g, '')
        .replace(/\s+/g, ' ')
        .trim()
        .slice(0, 40);
    const insert = `${space}${symbol}${words}`;
    const done = applyEdit({
        from: at,
        to: field.selectionEnd,
        insert,
        selectStart: at + insert.length,
        selectEnd: at + insert.length,
    });
    if (!done) return;
    forced = true;
    only = kind;
    spaced = space !== '';
}

/** Replace the typed "#…" with a link to the item, or ":…" with the emoji. */
function pick(option: Option): void {
    if (!trigger) return;
    if (option.kind === 'picker') {
        openPickerFromList(trigger);
        return;
    }
    if (option.kind === 'emoji') {
        const caret = trigger.start + option.id.length;
        const done = applyEdit({
            from: trigger.start,
            to: field.selectionStart,
            insert: option.id,
            selectStart: caret,
            selectEnd: caret,
        });
        if (!done) return;
        trigger = null;
        // Only the order of the picker's most used emojis depends on it.
        countEmojiUse(option.base ?? option.id).catch(() => {});
        return;
    }
    if (!band) return;
    const edit = citationEdit(
        field.value,
        trigger,
        field.selectionStart,
        option.label,
        citationPath(option.kind, band, option.id),
    );
    if (applyEdit(edit)) trigger = null;
}

/** Open the emoji picker, keeping where the emoji will go, or close it. */
function togglePicker(): void {
    if (picking) {
        picking = false;
        return;
    }
    pickAt = { start: field.selectionStart, end: field.selectionEnd };
    pickerQuery = '';
    pickerFromList = false;
    pickerTarget = root.closest('dialog') ?? undefined;
    picking = true;
}

/** Open the picker from the last row of a ":" list: the emoji picked there
 *  replaces the ":" and its name. The picker searches that name if it found
 *  emojis, and shows them all otherwise. */
function openPickerFromList(at: Trigger): void {
    pickAt = { start: at.start, end: field.selectionStart };
    // The rows on screen may be those of the word a letter ago.
    const found = emojis.query === at.query && emojis.items.length > 0;
    pickerQuery = found ? at.query : '';
    pickerFromList = true;
    pickerTarget = root.closest('dialog') ?? undefined;
    trigger = null;
    picking = true;
}

/** Where the picker opens from the list: under the ":". The field tells the
 *  popover which scrolls move it. */
const pickerAnchor = {
    get contextElement(): HTMLElement {
        return field;
    },
    getBoundingClientRect(): DOMRect {
        const caret = caretPosition(field, pickAt.start);
        const box = field.getBoundingClientRect();
        return new DOMRect(
            box.left + caret.left,
            box.top + caret.top,
            0,
            caret.height,
        );
    },
};

/** A press on the emoji button is not outside the picker: its click closes
 *  the picker, which would otherwise close on the press and open again. */
function keepPickerForItsButton(
    event: CustomEvent<{ target: EventTarget }>,
): void {
    if (emojiButton?.contains(event.detail.target as Node))
        event.preventDefault();
}

/** Put the emoji clicked in the picker where the selection was. The picker
 *  closes first: the sheet of a phone keeps the focus in it while open. */
async function insertEmoji(event: EmojiClickEvent): Promise<void> {
    const unicode = event.detail.unicode;
    if (!unicode) return;
    dropPicker();
    picking = false;
    await tick();
    // The sheet may release the page a frame later: an edit before that
    // would miss the browser's undo.
    field.focus();
    if (document.activeElement !== field)
        await new Promise((done) => requestAnimationFrame(done));
    let end = pickAt.end;
    // Letters typed after the click, while the picker loaded, belong to the
    // name it replaces.
    if (pickerFromList && field.value[pickAt.start] === ':') {
        const name = /^[\p{L}\p{N}_'’+-]*/u.exec(
            field.value.slice(pickAt.start + 1),
        );
        end = pickAt.start + 1 + (name?.[0].length ?? 0);
    }
    const caret = pickAt.start + unicode.length;
    applyEdit({
        from: pickAt.start,
        to: end,
        insert: unicode,
        selectStart: caret,
        selectEnd: caret,
    });
}

/** Keys of the list while it is open, then the formatting shortcuts. */
function handleKeydown(
    event: KeyboardEvent & { currentTarget: HTMLTextAreaElement },
): void {
    // A key that ends an IME composition belongs to the composition.
    if (open && !event.isComposing) {
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            const down = event.key === 'ArrowDown';
            navigated = true;
            if (current < 0) active = down ? 0 : options.length - 1;
            else
                active =
                    (current + (down ? 1 : -1) + options.length) %
                    options.length;
            return;
        }
        // With no option highlighted, Enter is a new line and Tab leaves the
        // field: the arrows reach the options.
        if ((event.key === 'Enter' || event.key === 'Tab') && current >= 0) {
            event.preventDefault();
            pick(options[current]);
            return;
        }
        if (event.key === 'Escape') {
            // Stopped here so a dialog around the field stays open.
            event.preventDefault();
            event.stopPropagation();
            dismissed = trigger?.start ?? null;
            return;
        }
    }
    // Before the suggestions arrive, Escape still means "no list for this
    // "#"": they would otherwise open right after it.
    if (event.key === 'Escape' && trigger) dismissed = trigger.start;
    if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey) {
        const action = { b: 'bold', i: 'italic', k: 'link' }[
            event.key.toLowerCase()
        ] as 'bold' | 'italic' | 'link' | undefined;
        if (action) {
            event.preventDefault();
            format(action);
            return;
        }
    }
    onkeydown?.(event);
}

/** Arrow keys move between the toolbar's buttons, as in any toolbar. */
function handleToolbarKeydown(
    event: KeyboardEvent & { currentTarget: HTMLDivElement },
): void {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const buttons = [...event.currentTarget.querySelectorAll('button')];
    const step = event.key === 'ArrowRight' ? 1 : -1;
    toolbarIndex = (toolbarIndex + step + buttons.length) % buttons.length;
    buttons[toolbarIndex].focus();
}

/** Keep the focus in the field: a tap on a button would hide the keyboard,
 *  and a blur would save the field halfway through an edit. */
function keepFocus(event: MouseEvent): void {
    event.preventDefault();
}

/** Hide the docked bar and the list once the focus leaves both the field and
 *  them. The dock lives in the body, so it reports its own focus loss. */
function leave(event: FocusEvent): void {
    const next = event.relatedTarget as Node | null;
    if (root.contains(next) || dock?.contains(next)) return;
    focused = false;
    trigger = null;
}

/** Track the keyboard, which covers the bottom of the page in a browser. */
function followKeyboard(): void {
    const view = window.visualViewport;
    if (!view) return;
    keyboardInset = Math.max(0, innerHeight - view.height - view.offsetTop);
    visibleHeight = view.height;
}

$effect(() => {
    const view = window.visualViewport;
    if (!focused || !docked.current || !view) return;
    followKeyboard();
    view.addEventListener('resize', followKeyboard);
    view.addEventListener('scroll', followKeyboard);
    return () => {
        view.removeEventListener('resize', followKeyboard);
        view.removeEventListener('scroll', followKeyboard);
    };
});

// The coloured copy of the text, drawn over the field whose own text is
// transparent. The "#" being typed shows while its list is open.
const segments = $derived(
    highlight(
        value,
        open && trigger
            ? {
                  start: trigger.start,
                  end: trigger.start + 1 + trigger.query.length,
              }
            : undefined,
    ),
);

// The copy follows the field's box: its size, font and scroll bar.
$effect(() => {
    const copy = backdrop;
    if (!copy) return;
    const sync = () => {
        copyTextLayout(field, copy);
        copy.scrollTop = field.scrollTop;
    };
    sync();
    const observer = new ResizeObserver(sync);
    observer.observe(field);
    return () => observer.disconnect();
});

// Measured when the list opens or its "#" moves, not on each keystroke: the
// measure lays the text out again.
const triggerStart = $derived(trigger?.start ?? null);
$effect(() => {
    if (!open || triggerStart === null) return;
    untrack(place);
});

// The caret moves without a key the field sees: a click, the selection
// handles, the space bar of a phone keyboard used as a trackpad.
$effect(() => {
    if (!focused) return;
    const follow = () => {
        if (document.activeElement === field) refresh();
    };
    document.addEventListener('selectionchange', follow);
    return () => document.removeEventListener('selectionchange', follow);
});

// The emojis are searched in IndexedDB at each letter: no server to spare.
$effect(() => {
    const start = emojiStart;
    const query = emojiQuery;
    if (start === null || query === null) return;
    let current = true;
    searchEmoji(query).then(
        (items) => {
            if (current) emojis = { start, query, items };
        },
        // Offline before the data was ever fetched: no list, the text stays.
        () => {},
    );
    return () => {
        current = false;
    };
});

// The two toolbars have not the same buttons, and the picker opens in a
// popover or a sheet: a switch between them starts again from the first
// button, with the picker closed.
let wasDocked = docked.current;
$effect(() => {
    const isDocked = docked.current;
    if (isDocked === wasDocked) return;
    wasDocked = isDocked;
    untrack(() => {
        toolbarIndex = 0;
        dropPicker();
        picking = false;
    });
});

// The picker is built on its first opening: its code and data load then.
$effect(() => {
    const host = pickerHost;
    if (!picking || !host) return;
    let cancelled = false;
    createEmojiPicker().then(
        (made) => {
            if (cancelled) return;
            picker = made;
            // The page's theme, which may not be the system's.
            made.classList.add(isDarkTheme() ? 'dark' : 'light');
            made.addEventListener('emoji-click', insertEmoji);
            host.append(made);
            const query = pickerQuery;
            const inSheet = docked.current;
            requestAnimationFrame(() => {
                const search = made.shadowRoot?.getElementById('search');
                if (!(search instanceof HTMLInputElement)) return;
                if (query) {
                    search.value = query;
                    search.dispatchEvent(new Event('input', { bubbles: true }));
                }
                // In the sheet of a phone, a focused search would bring the
                // keyboard back over the emojis.
                if (!inSheet) search.focus();
            });
        },
        // Its code could not load: an empty menu would stay open for nothing.
        () => {
            picking = false;
        },
    );
    return () => {
        cancelled = true;
        dropPicker();
    };
});

// The active option stays in sight when the arrows move it.
$effect(() => {
    if (!open || current < 0) return;
    const index = current;
    tick().then(() =>
        document
            .getElementById(optionId(index))
            ?.scrollIntoView({ block: 'nearest' }),
    );
});
</script>

{#snippet toolbar(isDocked: boolean)}
	<div
		role="toolbar"
		aria-label={m.richText_toolbar()}
		aria-controls={id}
		tabindex="-1"
		class="rich-toolbar"
		class:docked={isDocked}
		onkeydown={handleToolbarKeydown}
	>
		<button type="button" class="tool" aria-label={m.richText_bold()} title="{m.richText_bold()} (Ctrl+B)" aria-keyshortcuts="Control+B" tabindex={toolbarIndex === 0 ? 0 : -1} onmousedown={keepFocus} onclick={() => format('bold')}>
			<Bold size={18} strokeWidth={2.4} aria-hidden="true" />
		</button>
		<button type="button" class="tool" aria-label={m.richText_italic()} title="{m.richText_italic()} (Ctrl+I)" aria-keyshortcuts="Control+I" tabindex={toolbarIndex === 1 ? 0 : -1} onmousedown={keepFocus} onclick={() => format('italic')}>
			<Italic size={18} aria-hidden="true" />
		</button>
		<button type="button" class="tool" aria-label={m.richText_list()} title={m.richText_list()} tabindex={toolbarIndex === 2 ? 0 : -1} onmousedown={keepFocus} onclick={() => format('list')}>
			<List size={18} aria-hidden="true" />
		</button>
		<button type="button" class="tool" aria-label={m.richText_link()} title="{m.richText_link()} (Ctrl+K)" aria-keyshortcuts="Control+K" tabindex={toolbarIndex === 3 ? 0 : -1} onmousedown={keepFocus} onclick={() => format('link')}>
			<Link size={18} aria-hidden="true" />
		</button>
		<!-- Not above a phone's keyboard, which has an emoji key of its own. -->
		{#if !isDocked}
			<button bind:this={emojiButton} type="button" class="tool" aria-label={m.richText_emoji()} title="{m.richText_emoji()} (:)" aria-haspopup="dialog" aria-expanded={picking} tabindex={toolbarIndex === 4 ? 0 : -1} onclick={togglePicker}>
				<Smile size={18} aria-hidden="true" />
			</button>
		{/if}
		{#if canCite}
			<span class="separator" aria-hidden="true"></span>
			{#each CITE_BUTTONS as button, index (button.kind)}
				{@const Icon = ICONS[button.kind]}
				{@const position = (isDocked ? 4 : 5) + index}
				<!-- The name stays in the button when only the icon shows: it is
				     hidden from sight, not from a screen reader. -->
				<button type="button" class="cite-button" title="{button.label()} ({button.kind === 'member' ? '@' : '#'})" tabindex={toolbarIndex === position ? 0 : -1} onmousedown={keepFocus} onclick={() => cite(button.kind)}>
					<Icon size={16} aria-hidden="true" class="shrink-0" />
					<span class="cite-label">{button.label()}</span>
				</button>
			{/each}
		{/if}
	</div>
{/snippet}

{#snippet suggestions(isDocked: boolean)}
	<div
		id={listId}
		role="listbox"
		aria-label={trigger?.symbol === ':' ? m.richText_emojis() : m.richText_suggestions()}
		class="rich-suggestions"
		class:docked={isDocked}
		class:above={anchor.above}
		style:--anchor-top="{anchor.top}px"
		style:--anchor-left="{anchor.left}px"
	>
		{#each sections as section (section.kind)}
			{#if section.items.length > 0}
				<div role="group" aria-labelledby="{listId}-{section.kind}">
					<div id="{listId}-{section.kind}" class="section" role="presentation">{section.title}</div>
					{#each section.items as option (option.kind + option.id)}
						<!-- The keyboard reaches the options from the field, with
						     the arrows and aria-activedescendant. -->
						<!-- svelte-ignore a11y_click_events_have_key_events -->
						<div
							id={optionId(option.index)}
							role="option"
							tabindex="-1"
							aria-selected={option.index === current}
							class="option"
							onmousedown={keepFocus}
							onclick={() => pick(option)}
						>
							{#if option.kind === 'emoji'}
								<span class="option-emoji" aria-hidden="true">{option.id}</span>
							{:else if option.kind === 'picker'}
								<span class="option-emoji" aria-hidden="true"><Smile size={18} /></span>
							{:else}
								{@const Icon = ICONS[option.kind]}
								<Icon size={16} aria-hidden="true" class="shrink-0" />
							{/if}
							<span class="option-label">{option.label}</span>
							{#if option.detail}<span class="option-detail">{option.detail}</span>{/if}
						</div>
					{/each}
				</div>
			{/if}
		{/each}
	</div>
{/snippet}

<div
	bind:this={root}
	class="rich-text"
	onfocusin={() => {
		focused = true;
	}}
	onfocusout={leave}
>
	{#if !docked.current}
		{@render toolbar(false)}
	{/if}

	<div class="rich-field">
	<textarea
		bind:this={field}
		bind:value
		{id}
		{...rest}
		class={[rest.class, coloured && 'coloured']}
		onscroll={() => {
			if (backdrop) backdrop.scrollTop = field.scrollTop;
		}}
		aria-autocomplete="list"
		aria-controls={open ? listId : undefined}
		aria-activedescendant={open && current >= 0 ? optionId(current) : undefined}
		onkeydown={handleKeydown}
		oninput={(event) => {
			refresh();
			oninput?.(event);
		}}
	></textarea>
	{#if coloured}
		<!-- What the field shows: the same text, its marks greyed and its
		     citations as pills. The field's own text is transparent below. -->
		<div bind:this={backdrop} class="rich-backdrop" aria-hidden="true">
			{#each segments as segment, index (index)}<span class={segment.kind && `hl-${segment.kind}`}>{segment.text}</span>{/each}&#8203;
		</div>
	{/if}
	</div>

	{#if open && !docked.current}
		{@render suggestions(false)}
	{/if}

	<!-- On a phone the toolbar and the list sit above the keyboard while the
	     field has the focus. They move to the body: the page's content is a
	     stacking context of its own (its view transition name), which the
	     bottom navigation bar would cover. -->
	{#if docked.current && focused}
		<div
			bind:this={dock}
			use:portal
			onfocusout={leave}
			class="rich-dock"
			style:--keyboard-inset="{keyboardInset}px"
			style:--visible-height="{visibleHeight}px"
		>
			{#if open}
				{@render suggestions(true)}
			{/if}
			{@render toolbar(true)}
		</div>
	{/if}

	{#if !docked.current}
		<Popover
			open={picking}
			onOpenChange={(details) => { picking = details.open; }}
			finalFocusEl={() => field}
			positioning={{ placement: 'bottom-start', gutter: 4, getAnchorElement: () => (pickerFromList ? pickerAnchor : (emojiButton ?? null)) }}
			onInteractOutside={keepPickerForItsButton}
		>
			<Portal target={pickerTarget}>
				<Popover.Positioner class="z-50">
					<Popover.Content aria-label={m.richText_emoji()} class="card overflow-hidden border border-surface-200-800 bg-surface-50-950 shadow-lg outline-none">
						<div bind:this={pickerHost} class="emoji-host"></div>
					</Popover.Content>
				</Popover.Positioner>
			</Portal>
		</Popover>
	{:else}
		<!-- On a phone, the picker takes the place of the keyboard: the sheet
		     takes the focus, and its search does not. -->
		<Sheet bind:open={picking} title={m.richText_emojis()} target={pickerTarget} scroll={false} bleed onclose={dropPicker}>
			<div bind:this={pickerHost} class="emoji-host in-sheet"></div>
		</Sheet>
	{/if}
</div>

<style>
	.rich-text {
		position: relative;
	}

	.rich-field {
		position: relative;
	}

	/* The field keeps its box, caret and selection; its text is drawn by the
	   copy above it. */
	.coloured {
		color: transparent;
		caret-color: var(--color-surface-950-50);
	}
	.coloured::selection {
		color: transparent;
		background: color-mix(in oklab, var(--color-primary-500) 30%, transparent);
	}

	.rich-backdrop {
		position: absolute;
		inset: 0;
		overflow: hidden;
		pointer-events: none;
		user-select: none;
		white-space: pre-wrap;
		overflow-wrap: break-word;
		color: var(--color-surface-950-50);
	}
	.rich-backdrop .hl-mark,
	.rich-backdrop .hl-address {
		color: var(--color-surface-400-600);
	}
	.rich-backdrop .hl-link {
		text-decoration: underline;
	}
	/* A pill without padding: a padding would move the text after it away
	   from the caret, so the spread of a shadow draws the rounded edge. */
	.rich-backdrop .hl-cite {
		border-radius: 0.25rem;
		background: var(--color-primary-50-950);
		box-shadow: 0 0 0 2px var(--color-primary-50-950);
		color: var(--color-primary-800-200);
	}
	.rich-backdrop .hl-trigger {
		border-radius: 0.25rem;
		background: var(--color-primary-100-900);
		color: var(--color-primary-800-200);
	}

	/* The names of the cite buttons show when the bar is wide enough: a
	   pane on a wide screen can be narrow, so the bar's own width decides. */
	.rich-toolbar {
		container: rich-toolbar / inline-size;
		display: flex;
		align-items: center;
		gap: 0.125rem;
		padding-bottom: 0.25rem;
	}

	.rich-dock {
		position: fixed;
		inset-inline: 0;
		bottom: var(--keyboard-inset, 0px);
		z-index: 50;
		display: flex;
		flex-direction: column;
	}

	.rich-toolbar.docked {
		padding: 0.25rem 0.5rem;
		background: var(--color-surface-50-950);
		border-top: 1px solid var(--color-surface-200-800);
	}

	.tool {
		display: grid;
		place-items: center;
		width: 2rem;
		height: 2rem;
		border-radius: 0.375rem;
		color: var(--color-surface-700-300);
	}
	/* Eight buttons do not fit a phone at 48 px each: they share the width,
	   from 40 to 48 px wide, and keep a 48 px height. */
	.docked .tool,
	.docked .cite-button {
		flex: 1 1 0;
		min-width: 2.5rem;
		max-width: 3rem;
		height: 3rem;
		padding: 0;
		border: 0;
		justify-content: center;
	}
	.tool:hover {
		background: var(--color-surface-100-900);
	}

	.separator {
		flex: none;
		width: 1px;
		height: 1.25rem;
		margin-inline: 0.25rem;
		background: var(--color-surface-300-700);
	}

	.cite-button {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: 0.375rem;
		min-width: 2rem;
		height: 2rem;
		border-radius: 0.375rem;
		color: var(--color-surface-700-300);
		font-size: 0.875rem;
	}
	.cite-button:hover {
		background: var(--color-surface-100-900);
	}

	/* Hidden from sight only, as Tailwind's sr-only does. */
	.cite-label {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip-path: inset(50%);
		white-space: nowrap;
	}

	@container rich-toolbar (min-width: 40rem) {
		.cite-button {
			padding-inline: 0.625rem;
			border: 1px solid var(--color-surface-300-700);
			border-radius: 999px;
			height: 1.75rem;
		}
		.cite-button .cite-label {
			position: static;
			width: auto;
			height: auto;
			clip-path: none;
		}
	}

	.rich-suggestions {
		position: absolute;
		top: var(--anchor-top);
		left: var(--anchor-left);
		z-index: 40;
		width: min(20rem, 100%);
		max-height: 18rem;
		overflow-y: auto;
		padding-block: 0.25rem;
		border-radius: 0.625rem;
		background: var(--color-surface-50-950);
		box-shadow:
			0 8px 24px rgb(0 0 0 / 0.14),
			0 0 0 1px var(--color-surface-200-800);
	}
	.rich-suggestions.above {
		transform: translateY(-100%);
	}

	.rich-suggestions.docked {
		position: static;
		width: auto;
		margin: 0 0.5rem 0.5rem;
		max-height: min(18rem, calc(var(--visible-height, 100dvh) * 0.45));
		transform: none;
	}

	.section {
		padding: 0.375rem 0.75rem 0.125rem;
		font-size: 0.75rem;
		font-weight: 600;
		color: var(--color-surface-600-400);
	}

	.option {
		display: flex;
		align-items: center;
		gap: 0.625rem;
		min-height: 2.25rem;
		padding-inline: 0.75rem;
		font-size: 0.875rem;
		cursor: pointer;
	}
	.docked .option {
		min-height: 3rem;
		font-size: 1rem;
	}
	.option[aria-selected='true'] {
		background: var(--color-primary-50-950);
	}
	.option:hover {
		background: var(--color-surface-100-900);
	}

	/* Named apart from Skeleton's `label` utility, whose 100 % width made
	   the row overflow and cut the detail short. */
	.option-label {
		flex: 1 1 auto;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.option-emoji {
		flex: none;
		width: 1.5rem;
		font-size: 1.25rem;
		line-height: 1;
		text-align: center;
	}
	.docked .option-emoji {
		font-size: 1.5rem;
	}

	/* In a sheet, the host keeps the picker's height: the sheet slides out
	   with the picker already taken out. */
	.emoji-host.in-sheet {
		height: min(24rem, 60dvh);
	}

	/* The picker draws in its shadow DOM: its colours come from the theme
	   through its own variables. */
	.emoji-host :global(emoji-picker) {
		width: 21rem;
		max-width: calc(100vw - 1rem);
		height: 24rem;
		--background: var(--color-surface-50-950);
		--border-size: 0;
		--border-color: var(--color-surface-200-800);
		--button-hover-background: var(--color-surface-100-900);
		--button-active-background: var(--color-primary-100-900);
		--category-font-color: var(--color-surface-700-300);
		--indicator-color: var(--color-primary-700-300);
		--input-border-color: var(--color-surface-300-700);
		--input-font-color: var(--color-surface-950-50);
		--input-placeholder-color: var(--color-surface-600-400);
		--input-border-radius: 0.5rem;
		--input-padding: 0.375rem 0.625rem;
		--outline-color: var(--color-primary-700-300);
		--emoji-size: 1.5rem;
		--emoji-padding: 0.375rem;
	}

	.emoji-host.in-sheet :global(emoji-picker) {
		width: 100%;
		max-width: none;
		height: 100%;
		--background: var(--color-surface-100-900);
	}

	/* The detail keeps its width: the name is what gets cut on a long row. */
	.option-detail {
		flex: none;
		max-width: 50%;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font-size: 0.75rem;
		color: var(--color-surface-600-400);
	}

</style>
