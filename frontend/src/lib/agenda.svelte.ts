/**
 * The agenda: one list from the past to the future, opened on today.
 *
 * Two paged lists feed it. The events over come the latest first, and show
 * above the Today mark in time order. The others show below it, an event
 * going on among them. The list and the attendance table share what is here:
 * the months, the neighbours of an event, and the scrolling.
 */

import type { InfiniteData, Query, QueryKey } from '@tanstack/svelte-query';
import { tick } from 'svelte';
import { prefersReducedMotion } from 'svelte/motion';
import { TOLERANCE_PX } from '#lib/actions/quickReturn.ts';
import { isOver } from '#lib/eventDates.ts';
import { formatEventDay } from '#lib/format.ts';
import type { ListItem, ListNeighbors } from '#lib/list-neighbors.svelte.ts';
import { queryClient } from '#lib/query.ts';

/** An event of the agenda, as far as its place goes. */
interface AgendaEvent {
    id: string;
    start_date: string;
    end_date?: string | null;
    all_day?: boolean;
    ends_at?: string;
}

/** A line of the agenda: an event, or the Today mark, with the day it
 *  marks. */
export type AgendaEntry<T> =
    | { kind: 'event'; event: T }
    | { kind: 'today'; key: 'today'; day: Date };

/** The lines of one month, under its heading. */
export interface AgendaMonth<T> {
    key: string;
    /** "December 2026". */
    label: string;
    entries: AgendaEntry<T>[];
}

/** Each event once, at its first place. A page read after an event moved
 *  to the other side can repeat the last one of the page before. */
function once<T extends AgendaEvent>(events: T[]): T[] {
    const seen = new Set<string>();
    return events.filter((event) => {
        if (seen.has(event.id)) return false;
        seen.add(event.id);
        return true;
    });
}

/** The two sides of the agenda, each event once. An event that ended between
 *  the two reads shows on the side the clock gives it. */
export function agendaSides<T extends AgendaEvent>(
    endedPages: T[],
    upcomingPages: T[],
    now = new Date(),
): { above: T[]; below: T[] } {
    const ended = once(endedPages);
    const endedIds = new Set(ended.map((event) => event.id));
    const below = once(upcomingPages).filter(
        (event) => !endedIds.has(event.id) || !isOver(event, now),
    );
    const belowIds = new Set(below.map((event) => event.id));
    const above = ended.filter((event) => !belowIds.has(event.id)).reverse();
    return { above, below };
}

/** The month of a date, as a key and a heading. An all-day event keeps its
 *  UTC day. */
function month(iso: string, allDay: boolean): { key: string; label: string } {
    const date = new Date(iso);
    const year = allDay ? date.getUTCFullYear() : date.getFullYear();
    const index = allDay ? date.getUTCMonth() : date.getMonth();
    return {
        key: `${year}-${String(index).padStart(2, '0')}`,
        label: formatEventDay(iso, allDay, { month: 'long', year: 'numeric' }),
    };
}

/**
 * The agenda by month, with the Today mark between the two sides. An event
 * going on started before today, but shows under today's month, below the
 * mark: the months keep their order down the list. An all-day event takes
 * its UTC day and a timed one the local day, so around midnight a month can
 * come back after the next one: it then gets a heading of its own.
 */
export function agendaMonths<T extends AgendaEvent>(
    above: T[],
    below: T[],
    now = new Date(),
): AgendaMonth<T>[] {
    const today = month(now.toISOString(), false);
    const lines: {
        month: { key: string; label: string };
        entry: AgendaEntry<T>;
    }[] = [
        ...above.map((event) => ({
            month: month(event.start_date, event.all_day ?? false),
            entry: { kind: 'event' as const, event },
        })),
        { month: today, entry: { kind: 'today', key: 'today', day: now } },
        ...below.map((event) => ({
            month:
                new Date(event.start_date) < now
                    ? today
                    : month(event.start_date, event.all_day ?? false),
            entry: { kind: 'event' as const, event },
        })),
    ];
    const months: AgendaMonth<T>[] = [];
    const keys = new Set<string>();
    for (const line of lines) {
        const last = months.at(-1);
        if (last && last.label === line.month.label) {
            last.entries.push(line.entry);
            continue;
        }
        // The keys of a keyed each must differ.
        const key = keys.has(line.month.key)
            ? `${line.month.key}-${months.length}`
            : line.month.key;
        keys.add(key);
        months.push({ key, label: line.month.label, entries: [line.entry] });
    }
    return months;
}

/**
 * The neighbour of an event in the agenda, on one side, from where the event
 * stands in each side. The side above runs back in time, so its next item is
 * the previous one of the agenda. The latest event over comes just before the
 * first one below. When the neighbour is on the other side and that side has
 * none, such as while it loads, the detail's own neighbour serves:
 * `fallback`. It serves too when the agenda does not hold the event.
 */
export function agendaNeighbor<T extends ListItem>(
    ended: ListNeighbors<T>,
    upcoming: ListNeighbors<T>,
    side: 'previous' | 'next',
    fallback: string | null,
): ListItem | null {
    const detail = fallback ? { id: fallback } : null;
    if (upcoming.found) {
        if (side === 'next') return upcoming.next;
        return upcoming.previous ?? ended.first ?? detail;
    }
    if (ended.found) {
        if (side === 'previous') return ended.next;
        return ended.previous ?? upcoming.first ?? detail;
    }
    return detail;
}

/** Whether a side of the agenda has more than its first page. */
export function pastFirstPage(key: QueryKey): boolean {
    const data = queryClient.getQueryData<InfiniteData<unknown>>(key);
    return (data?.pages.length ?? 0) > 1;
}

/** The query loads one more page. A first load or a refetch of all the
 *  pages is not that: cancelled, a first load would leave the side empty,
 *  and a refetch would leave old answers on screen. */
function loadingNextPage(query: Query): boolean {
    return (
        query.state.fetchStatus === 'fetching' &&
        query.state.fetchMeta?.fetchMore !== undefined
    );
}

/** Keep only the first page of a side of the agenda, as when it opens. */
export function firstPageOnly(key: QueryKey) {
    queryClient.setQueryData<InfiniteData<unknown>>(key, (data) => {
        if (!data || data.pages.length <= 1) return data;
        return {
            pages: data.pages.slice(0, 1),
            pageParams: data.pageParams.slice(0, 1),
        };
    });
}

/** How long to wait at most for the rows to fade out before a jump. The fade
 *  takes 90ms in `app.css`. */
const FADE_OUT_MAX_MS = 200;

/** Wait for the rows to fade out. A timer serves when no transition ends,
 *  such as in a hidden tab. */
function fadedOut(rows: HTMLElement): Promise<void> {
    return new Promise((done) => {
        const finish = () => {
            clearTimeout(timer);
            rows.removeEventListener('transitionend', ended);
            done();
        };
        const ended = (event: TransitionEvent) => {
            if (event.target === rows && event.propertyName === 'opacity')
                finish();
        };
        const timer = setTimeout(finish, FADE_OUT_MAX_MS);
        rows.addEventListener('transitionend', ended);
    });
}

/** The direction the reader scrolls in, null before they scroll, and the
 *  position where it was last decided. */
export interface ScrollDirection {
    direction: 'up' | 'down' | null;
    anchor: number;
}

/** The direction after one scroll event, at `top`. The distance runs from
 *  the anchor, so the tolerance applies to the whole gesture, not to each
 *  frame of it. The tolerance is the one of the bars that leave on scroll:
 *  a tap carries a few pixels of scroll with it. */
export function scrollStep(
    state: ScrollDirection,
    top: number,
): ScrollDirection {
    const travel = top - state.anchor;
    if (Math.abs(travel) < TOLERANCE_PX) return state;
    return { direction: travel < 0 ? 'up' : 'down', anchor: top };
}

/** Scroll without the smooth motion when the reader asks for less motion. */
function scrollBehavior(smooth: boolean): ScrollBehavior {
    return smooth && !prefersReducedMotion.current ? 'smooth' : 'instant';
}

/**
 * The scrolling of the agenda: opening on today, coming back to it, and
 * loading older events while the rows on screen stay put.
 *
 * `scroller` is the box that scrolls, null for the page. `stickyTop` is the
 * height of what stays stuck at the top of it, such as the month heading,
 * which covers the rows that scroll under it.
 */
export class AgendaScroll {
    /** The row the agenda opens on is on screen. */
    openingInView = $state(true);
    /** It is above the screen: the way back to today is up. */
    openingAbove = $state(false);
    /** The room to leave under the list, so the row it opens on can reach
     *  the top of the screen. Few events ahead leave the list shorter. */
    room = $state(0);
    /** The list is scrolling back to today: on the way, today is off screen
     *  for a moment, and the floating Today button must not show for it. */
    returning = $state(false);
    /** The top or the bottom of the rows loaded is on screen: the reader can
     *  go no further for now. */
    atEnd = $state(false);
    /** The rows fade out before a jump back to today. Set it on the rows
     *  as `data-agenda-fade`. */
    fade = $state<'' | 'out'>('');

    #opening: HTMLElement | null = null;
    /** `#rowsBelow` when the room was last set or trimmed. */
    #roomBelow = 0;
    #endsOnScreen = new Set<HTMLElement>();
    /** The direction the reader scrolls in, null before they scroll. */
    #direction = $state<'up' | 'down' | null>(null);
    /** The position where the direction was last decided. */
    #anchor = 0;
    #returnTimer: ReturnType<typeof setTimeout> | undefined;
    #scroller: () => HTMLElement | null;
    #stickyTop: () => number;

    constructor(scroller: () => HTMLElement | null, stickyTop: () => number) {
        this.#scroller = scroller;
        this.#stickyTop = stickyTop;
    }

    /** The top of the visible rows, on screen. */
    #viewTop(): number {
        const box = this.#scroller();
        return (box ? box.getBoundingClientRect().top : 0) + this.#stickyTop();
    }

    /** The height of the visible rows, under the sticky top and above the
     *  navigation bar of a phone. */
    #viewHeight(): number {
        const box = this.#scroller();
        if (box) return box.clientHeight - this.#stickyTop();
        // The bar may reach below the window (see `--sai-bottom-gap`): only
        // the part above the bottom edge hides rows.
        const nav = document
            .querySelector('nav[data-nav="bar"]')
            ?.getBoundingClientRect();
        const bar = nav?.height ? Math.max(0, window.innerHeight - nav.top) : 0;
        return window.innerHeight - bar - this.#stickyTop();
    }

    /** Scroll the box, or the page, by `top` pixels. This scroll does not
     *  change the reader's direction. */
    #scrollBy(top: number, smooth = false) {
        (this.#scroller() ?? window).scrollBy({
            top,
            behavior: scrollBehavior(smooth),
        });
        this.#anchor = this.#scrollTop();
    }

    /** Open the agenda with `row` on screen. If `row` shows when the agenda
     *  opens on today, open on today. Otherwise, scroll `row` to the middle
     *  of the screen. */
    openWith(list: HTMLElement, row: Element) {
        const opening = this.#opening;
        if (opening?.isConnected) {
            // Where `row` will be once the opening row is at the top. A
            // scroll stops on a device pixel, so allow a pixel either way.
            const from = opening.getBoundingClientRect().top;
            const { top, bottom } = row.getBoundingClientRect();
            if (top - from > -1 && bottom - from < this.#viewHeight() + 1) {
                void this.toToday(list);
                return;
            }
        }
        row.scrollIntoView({ block: 'center' });
        this.#forgetDirection();
    }

    /** How far the box, or the page, is scrolled. On iOS a list can scroll
     *  past its top and bounce back: that does not count. A bounce at the
     *  bottom does not matter: the bottom of the rows is on screen then, and
     *  the button shows anyway. */
    #scrollTop(): number {
        const box = this.#scroller() ?? document.scrollingElement;
        return Math.max(box?.scrollTop ?? 0, 0);
    }

    /** The floating Today button shows while today is off screen, when the
     *  reader scrolls back toward it or reaches an end of the agenda. It
     *  hides while the reader scrolls away, and on the way back to today. */
    get showsTodayButton(): boolean {
        return (
            !this.openingInView &&
            !this.returning &&
            (this.#towardToday() || this.atEnd)
        );
    }

    /** The reader scrolls toward today. Today is up when its row is above
     *  the screen. */
    #towardToday(): boolean {
        return this.#direction === (this.openingAbove ? 'up' : 'down');
    }

    /** Forget the reader's direction, from where the agenda stands now. */
    #forgetDirection() {
        this.#direction = null;
        this.#anchor = this.#scrollTop();
    }

    /** Attach to the agenda: follow the direction the reader scrolls in. */
    followScroll = (el: HTMLElement) => {
        const target = this.#scroller() ?? window;
        this.#forgetDirection();
        // Under a detail, the list is not displayed. A display: none box
        // has no size.
        let shown = true;
        let hidden = false;
        const sizes = new ResizeObserver(([entry]) => {
            shown = entry.contentRect.height > 0;
        });
        sizes.observe(el);
        /** Take one scroll event into account, unless the app made it. */
        const onScroll = () => {
            // Under a detail, the page scrolls the detail, not the agenda.
            if (!shown) {
                hidden = true;
                this.#forgetDirection();
                return;
            }
            // Back from a detail, the first scroll puts the list back where
            // it was. On the way back to today, the app scrolls too.
            if (hidden || this.returning) {
                hidden = false;
                this.#forgetDirection();
                return;
            }
            const next = scrollStep(
                { direction: this.#direction, anchor: this.#anchor },
                this.#scrollTop(),
            );
            this.#anchor = next.anchor;
            this.#direction = next.direction;
        };
        target.addEventListener('scroll', onScroll, { passive: true });
        return () => {
            sizes.disconnect();
            target.removeEventListener('scroll', onScroll);
        };
    };

    /** Attach to the top or the bottom of the rows loaded. */
    end = (el: HTMLElement) =>
        this.near((onScreen) => {
            if (onScreen) this.#endsOnScreen.add(el);
            else this.#endsOnScreen.delete(el);
            this.atEnd = this.#endsOnScreen.size > 0;
        }, '0px')(el);

    /** Attach to the first row not over, or to what stands in its place. */
    opening = (el: HTMLElement) => {
        this.#opening = el;
        const root = this.#scroller();
        let observer: IntersectionObserver | null = null;
        let watchedBelow: number | null = null;
        /** Watch the row below what is stuck at the top, as measured now. */
        const watch = () => {
            // A hidden list measures what is stuck below zero: nothing covers
            // the rows then.
            const measured = this.#stickyTop();
            const stuck = Number.isFinite(measured) ? Math.max(0, measured) : 0;
            if (watchedBelow !== null && Math.abs(stuck - watchedBelow) < 0.5) {
                return;
            }
            watchedBelow = stuck;
            // The first report of a new observer only says where the row is:
            // it must not end a return to today under way.
            let settled = observer === null;
            observer?.disconnect();
            observer = new IntersectionObserver(
                ([entry]) => {
                    const report = settled;
                    settled = true;
                    this.openingInView = entry.isIntersecting;
                    if (report && entry.isIntersecting) {
                        this.#returned();
                        this.#forgetDirection();
                    }
                    this.openingAbove =
                        !entry.isIntersecting &&
                        entry.boundingClientRect.top <
                            (entry.rootBounds?.top ?? 0);
                },
                { root, rootMargin: `${-stuck}px 0px 0px 0px` },
            );
            observer.observe(el);
        };
        watch();
        // The list may start hidden, under an event opened straight on a
        // phone. The row takes its size when the list shows: measure again.
        const resize = new ResizeObserver(watch);
        resize.observe(el);
        return () => {
            resize.disconnect();
            observer?.disconnect();
            if (this.#opening === el) this.#opening = null;
        };
    };

    /** Attach to the top or the bottom of the list: `set` learns whether it
     *  is within `margin` (a root margin) of the screen. */
    near =
        (set: (near: boolean) => void, margin: string) => (el: HTMLElement) => {
            const observer = new IntersectionObserver(
                ([entry]) => set(entry.isIntersecting),
                { root: this.#scroller(), rootMargin: margin },
            );
            observer.observe(el);
            return () => {
                observer.disconnect();
                set(false);
            };
        };

    /** Scroll to today, with `room` enough under the rows of `list`. The
     *  room shows in an element marked `data-agenda-room`, in the list or
     *  after it. */
    async toToday(list: HTMLElement | undefined, smooth = false) {
        const below = this.#rowsBelow(list);
        const room = below === null ? Number.NaN : this.#viewHeight() - below;
        if (below !== null && Number.isFinite(room)) {
            this.room = Math.max(0, room);
            this.#roomBelow = below;
            await tick();
        }
        this.goToday(smooth);
    }

    /** Rows came in under the rows of `list`: they fill some of the room,
     *  which shrinks by their height. The list keeps its height, so nothing
     *  moves on screen, even if the screen got taller or shorter since. */
    trimRoom(list: HTMLElement | undefined) {
        if (this.room === 0) return;
        const below = this.#rowsBelow(list);
        if (below === null) return;
        const added = below - this.#roomBelow;
        this.#roomBelow = below;
        if (added > 0) this.room = Math.max(0, this.room - added);
    }

    /** How far the rows of `list` reach under the top of the row the agenda
     *  opens on, without the room. Null when it cannot be measured: no such
     *  row, or a list hidden under a detail. */
    #rowsBelow(list: HTMLElement | undefined): number | null {
        const el = this.#opening;
        if (!list?.getClientRects().length || !el?.isConnected) return null;
        const room = list.querySelector<HTMLElement>('[data-agenda-room]');
        const bottom =
            list.getBoundingClientRect().bottom - (room?.offsetHeight ?? 0);
        const below = bottom - el.getBoundingClientRect().top;
        return Number.isFinite(below) ? below : null;
    }

    /**
     * Back to today, and to the agenda as it opens: the pages loaded since,
     * on the sides that `keys` give, go. With no page to drop, the agenda
     * scrolls to today. Otherwise the rows on screen go too, so the rows
     * fade out, the agenda jumps to today, and the rows fade in.
     *
     * A next page still loading would land after the jump and bring older or
     * later events back. So it is dropped first, and no page loads until
     * today shows: the lists check `returning` before they load.
     *
     * `leave` swaps the lists for those of `keys`, as when the agenda had
     * opened on an event: the rows on screen go, as with pages to drop.
     */
    async backToToday(
        list: HTMLElement | undefined,
        keys: QueryKey[],
        leave?: () => void,
    ) {
        this.#returning();
        await Promise.all(
            keys.map((queryKey) =>
                queryClient.cancelQueries({
                    queryKey,
                    predicate: loadingNextPage,
                }),
            ),
        );
        if (!leave && !keys.some(pastFirstPage)) {
            await this.toToday(list, true);
            return;
        }
        if (list && !prefersReducedMotion.current) {
            this.fade = 'out';
            await fadedOut(list);
        }
        // A refetch of all the pages, started meanwhile, would bring them
        // back after the jump.
        await Promise.all(
            keys.map((queryKey) => queryClient.cancelQueries({ queryKey })),
        );
        for (const key of keys) firstPageOnly(key);
        leave?.();
        await tick();
        await this.toToday(list);
        this.fade = '';
    }

    /** Scroll to the row the agenda opens on, just under the sticky top. The
     *  Today mark is then just above the screen. */
    goToday(smooth = false) {
        const el = this.#opening;
        if (!el?.isConnected) return;
        if (smooth) this.#returning();
        this.#scrollBy(
            el.getBoundingClientRect().top - this.#viewTop(),
            smooth,
        );
    }

    /** Whether the agenda stands on today, as it opens: the row it opens on
     *  just under the sticky top. A scroll stops on a device pixel, so allow
     *  a pixel either way. False while the list is hidden under a detail. */
    standsOnToday(): boolean {
        const el = this.#opening;
        if (!el?.isConnected || el.getClientRects().length === 0) return false;
        return Math.abs(el.getBoundingClientRect().top - this.#viewTop()) < 1;
    }

    /** Mark the way back to today, until today shows. A smooth scroll takes
     *  well under that, so after 1.5 s it is over anyway: today may not
     *  reach the screen, if the reader scrolled elsewhere meanwhile. */
    #returning() {
        this.returning = true;
        clearTimeout(this.#returnTimer);
        this.#returnTimer = setTimeout(() => this.#returned(), 1500);
    }

    /** The way back to today is over. */
    #returned() {
        clearTimeout(this.#returnTimer);
        this.returning = false;
    }

    /**
     * Note where the first row on screen stands, before rows come in above
     * it. The function returned puts it back there once they have. Rows carry
     * `data-agenda-row`. A list off screen has no row to keep.
     */
    holdPlace(list: HTMLElement): () => void {
        const top = this.#viewTop();
        for (const row of list.querySelectorAll<HTMLElement>(
            '[data-agenda-row]',
        )) {
            const box = row.getBoundingClientRect();
            if (box.height === 0 || box.bottom <= top) continue;
            return () => {
                if (!row.isConnected) return;
                const moved = row.getBoundingClientRect().top - box.top;
                if (moved !== 0) this.#scrollBy(moved);
            };
        }
        return () => {};
    }
}

/** Sent when the Agenda tab is tapped while the agenda shows: back to today. */
export const AGENDA_TODAY = 'agenda-today';
