<script lang="ts">
import { Capacitor } from '@capacitor/core';
import {
    Check,
    ChevronDown,
    ChevronLeft,
    ChevronRight,
    Download,
    ExternalLink,
    Pencil,
    Play,
    Share2,
    X,
} from '@lucide/svelte';
import { createQuery, noop, type QueryKey } from '@tanstack/svelte-query';
import { onMount } from 'svelte';
import { MediaQuery } from 'svelte/reactivity';
import { dragToScroll } from '#lib/actions/dragToScroll.ts';
import { quickReturn } from '#lib/actions/quickReturn.ts';
import { zoomGestures } from '#lib/actions/zoomGestures.ts';
import { apiUrl } from '#lib/api.ts';
import { compareVoices, type Part } from '#lib/attachments.ts';
import { TWO_PANES } from '#lib/breakpoints.ts';
import { overlaysSettled } from '#lib/close-on-back.svelte.ts';
import AttachmentGrid from '#lib/components/AttachmentGrid.svelte';
import Fab from '#lib/components/Fab.svelte';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import InstrumentRow from '#lib/components/InstrumentRow.svelte';
import InstrumentSheet from '#lib/components/InstrumentSheet.svelte';
import Markdown from '#lib/components/Markdown.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PdfViewer from '#lib/components/PdfViewer.svelte';
import PendingSpinner from '#lib/components/PendingSpinner.svelte';
import PickerSheet from '#lib/components/PickerSheet.svelte';
import Sheet from '#lib/components/Sheet.svelte';
import SwipeContainer from '#lib/components/SwipeContainer.svelte';
import ZoomControls from '#lib/components/ZoomControls.svelte';
import { formatDuration } from '#lib/duration.ts';
import { openFile } from '#lib/file-actions.ts';
import { formatDay, formatList } from '#lib/format.ts';
import { instrumentKindLabel, instrumentKindNames } from '#lib/instruments.ts';
import { ALL_SCOPE, READ_PARAM } from '#lib/nav.ts';
import { neighborPreview } from '#lib/neighbor-preview.svelte.ts';
import { hasFile } from '#lib/offline/files.ts';
import * as m from '#lib/paraglide/messages.js';
import { locales } from '#lib/paraglide/runtime.js';
import { Pending } from '#lib/pending.svelte.ts';
import { pieceNeighbors } from '#lib/piece-neighbors.ts';
import {
    type InstrumentOption,
    type PieceDetail,
    type PieceDetailResponse,
    pieceDetailData,
    type SetlistContext,
} from '#lib/pieces.ts';
import { pieceIndexOptions } from '#lib/queries/pieces.ts';
import { setlistOptions } from '#lib/queries/setlists.ts';
import { loadDetail, queryClient } from '#lib/query.ts';
import { foldText } from '#lib/search.ts';
import { shareThing } from '#lib/share.ts';
import { SheetZoom } from '#lib/sheet-zoom.svelte.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { offline } from '#lib/stores/network.ts';
import { partitionInstrument } from '#lib/stores/partitionInstrument.svelte.ts';
import { partitionViewer } from '#lib/stores/partitionViewer.svelte.ts';
import { toaster } from '#lib/toast.ts';
import { afterNavigate, goto, preloadData } from '$app/navigation';
import { page } from '$app/state';

/** The piece page, once the piece is there: see +page.svelte, which shows a
 *  skeleton until then. It renders from its own route and from the activity
 *  feed's polymorphic detail route. */
interface Props {
    data: {
        fanfare: { slug: string; name: string };
        musician: {
            id: string;
            is_board: boolean;
            primary_instrument_id: string | null;
        };
        instruments: InstrumentOption[];
        /** Missing from a context cached before the backend sent it. */
        other_instruments?: InstrumentOption[];
        piece: PieceDetail;
        setlist: SetlistContext | null;
        previousId?: string | null;
        nextId?: string | null;
    };
    preview?: boolean;
    /** A swipe has committed to this preview: declare the header now, so the
     *  chrome names the panel sliding in rather than the one leaving. */
    committed?: boolean;
    backHref?: string;
}

let {
    data,
    preview = false,
    committed = false,
    backHref: backHrefOverride,
}: Props = $props();

const piece = $derived(data.piece);

const fanfareSlug = $derived(data.fanfare.slug);
// Scope slug ('all' in the aggregated view, the band slug in mono): drives the
// back/return navigation so it stays in the scope the detail was opened from.
const scopeSlug = $derived(page.params.slug);
const isAll = $derived(scopeSlug === ALL_SCOPE);

// Reading context when the piece was opened from a setlist (?setlist=&pos=).
// The refreshed copy brings the current position.
const setlistCtx = $derived(data.setlist);

// A partitions URL that stays in the current scope (?f carries the band in the
// aggregated "all" view), optionally with a setlist reading position.
function scopedPieceHref(id: string, position?: number): string {
    const base = `/fanfare/${scopeSlug}/partitions/${id}`;
    const params = new URLSearchParams();
    if (isAll) params.set('f', fanfareSlug);
    if (position !== undefined && setlistCtx) {
        params.set('setlist', setlistCtx.id);
        params.set('pos', String(position));
    }
    const qs = params.toString();
    return qs ? `${base}?${qs}` : base;
}
const setlistCtxHref = $derived(
    setlistCtx
        ? isAll
            ? `/fanfare/all/partitions/setlists/${setlistCtx.id}?f=${fanfareSlug}`
            : `/fanfare/${fanfareSlug}/partitions/setlists/${setlistCtx.id}`
        : null,
);
const backHref: string = $derived(
    backHrefOverride ?? setlistCtxHref ?? `/fanfare/${scopeSlug}/partitions`,
);
// While reading in a setlist, the context (name + position) lives in the header
// subtitle rather than a banner above the content.
const setlistSubtitle = $derived(
    setlistCtx
        ? `${setlistCtx.name} · ${m.setlists_position({ position: setlistCtx.position + 1, total: setlistCtx.size })}`
        : null,
);
const arrangers = $derived(piece.arrangers as { name: string }[]);
// Who arranged the piece and when it arrived. The two are joined by a middle
// dot rather than a sentence: the date is the day the file was uploaded, which
// "arranged by X on <date>" would quietly claim was the day it was written.
const provenance = $derived(
    arrangers.length > 0
        ? `${m.partitions_arrangedBy({ names: formatList(arrangers.map((a) => a.name)) })} · ${formatDay(piece.created_at)}`
        : m.partitions_addedOn({ date: formatDay(piece.created_at) }),
);
// The setlist wins the one subtitle line: mid-setlist, where you are in it is
// what you need, and the provenance is there to be read at leisure. The
// duration leads, so a narrow header cuts the date rather than it; mid-setlist,
// the setlist's own rows show it.
const subtitle = $derived(
    setlistSubtitle ??
        (piece.duration_seconds
            ? `${formatDuration(piece.duration_seconds)} · ${provenance}`
            : provenance),
);
const myInstrumentId = $derived(
    data.musician.primary_instrument_id as string | null,
);

// The line-up first, then the instruments the band keeps sheet music for
// without playing them, such as the conductor.
const otherInstruments = $derived(
    (data.other_instruments ?? []) as { id: string; kind: string }[],
);
const bandInstruments = $derived([
    ...(data.instruments as { id: string; kind: string }[]),
    ...otherInstruments,
]);
const otherIds = $derived(new Set(otherInstruments.map((i) => i.id)));

// Instruments (in band order) that actually have a part in this piece.
const availableInstruments = $derived(
    bandInstruments.filter((inst) =>
        piece.parts.some((p: Part) => p.instrument_ids.includes(inst.id)),
    ),
);

const defaultInstrumentId = $derived(
    availableInstruments.find((i) => i.id === myInstrumentId)?.id ??
        availableInstruments[0]?.id ??
        null,
);

// The pick outlives the piece, so reading the library on someone else's desk
// survives a swipe. Ignored when it belongs to another band: it is a bare id,
// and moving bands must not leave a foreign instrument selected.
const stickyInstrumentId = $derived(
    bandInstruments.some((i) => i.id === partitionInstrument.id)
        ? partitionInstrument.id
        : null,
);

const selectedInstrumentId = $derived(
    stickyInstrumentId ?? defaultInstrumentId,
);

const selectedInstrument = $derived(
    bandInstruments.find((i) => i.id === selectedInstrumentId) ?? null,
);

// The picked desk keeps its place in the list even where this piece has no part
// for it — dropping it would leave the select naming some other instrument
// while the sheet area says there is nothing to read.
const instrumentOptions = $derived(
    bandInstruments.filter(
        (inst) =>
            inst.id === selectedInstrumentId ||
            availableInstruments.some((a) => a.id === inst.id),
    ),
);

// The parts in voice order: 1, 2, 3 within a desk. The database keeps no
// order, so everything that lists or picks a part reads from this.
const voiceOrdered = $derived([...(piece.parts as Part[])].sort(compareVoices));

const selectedParts = $derived(
    selectedInstrumentId
        ? voiceOrdered.filter((p: Part) =>
              p.instrument_ids.includes(selectedInstrumentId),
          )
        : [],
);

// The hand-picked voice, remembered together with the piece and desk it was
// picked for, so changing either falls back to the first voice. Derived rather
// than reset by an effect: opening the reader on a given part sets its desk in
// the same tick, and a reset effect would undo the pick before it is read.
let chosenPart = $state<{
    partId: string;
    instrumentId: string | null;
    pieceId: string;
} | null>(null);

const chosenPartId = $derived(
    chosenPart?.pieceId === piece.id &&
        chosenPart?.instrumentId === selectedInstrumentId
        ? chosenPart.partId
        : null,
);

/** Remember a hand-picked voice against the desk currently showing. */
function pickVoice(partId: string): void {
    chosenPart = {
        partId,
        instrumentId: selectedInstrumentId,
        pieceId: piece.id,
    };
}

const activePart = $derived(
    selectedParts.find((p: Part) => p.id === chosenPartId) ??
        selectedParts[0] ??
        null,
);

// The band's instruments a part is written for, in the band's own order.
function partDesks(p: Part): { id: string; kind: string }[] {
    return bandInstruments.filter((inst) => p.instrument_ids.includes(inst.id));
}

/** Each part with its desks, by id: what a tile looks a file up in. */
const partsById = $derived(
    new Map(
        (piece.parts as Part[]).map((p) => [
            p.id,
            { part: p, desks: partDesks(p) },
        ]),
    ),
);

// Parts in reading order: the reader's own desk first, then the band's order,
// then voices 1, 2, 3 within a desk. A part written for no instrument the band
// has sinks to the end — nothing can bring it up in the reader, so it is only
// ever a plain file.
const sortedParts = $derived.by(() => {
    function rank(p: Part): number {
        if (myInstrumentId && p.instrument_ids.includes(myInstrumentId)) {
            return -1;
        }
        const idx = bandInstruments.findIndex((inst) =>
            p.instrument_ids.includes(inst.id),
        );
        return idx === -1 ? bandInstruments.length : idx;
    }
    return [...voiceOrdered].sort((a, b) => rank(a) - rank(b));
});

// What the piece carries: the parts read on the desks, then the extra files. A
// part opens in the reader, an extra file goes out to whatever opens it.
const otherFiles = $derived(piece.attachments ?? []);

/** Each part's rank among the parts sharing a desk, keyed `part:desk`. Only
 *  desks with several parts are numbered. */
const voiceRanks = $derived.by(() => {
    const ranks = new Map<string, number>();
    for (const inst of bandInstruments) {
        const siblings = voiceOrdered.filter((o) =>
            o.instrument_ids.includes(inst.id),
        );
        if (siblings.length < 2) continue;
        siblings.forEach((o, i) => {
            ranks.set(`${o.id}:${inst.id}`, i + 1);
        });
    }
    return ranks;
});

/** Rank among the parts sharing a desk, in voice order, or none when it is
 *  the only one. The caption and the desk pill both show it. */
function voiceRank(p: Part, deskId: string): number | null {
    return voiceRanks.get(`${p.id}:${deskId}`) ?? null;
}

/** Letters and digits only, without case or accents: "Trompette-1." and
 *  "trompette 1" are the same label. */
function bare(text: string): string {
    return foldText(text).replace(/[^\p{L}\p{N}]+/gu, '');
}

/** A part's desks, the reader's own first: the caption, the pill and the
 *  voice number lead with it. */
function mineFirst<T extends { id: string }>(desks: T[]): T[] {
    return [
        ...desks.filter((d) => d.id === myInstrumentId),
        ...desks.filter((d) => d.id !== myInstrumentId),
    ];
}

/** A part's own label. Null when it is empty, or when it only repeats the
 *  names of its desks, with or without its voice number, in any language of
 *  the app. Each reader sees their own desk first, so the names may come in
 *  any of those orders, and the answer is the same for every reader. */
function ownLabel(
    part: Part,
    desks: { id: string; kind: string }[],
): string | null {
    const label = part.label?.trim();
    if (!label || desks.length === 0) return null;
    const said = bare(label);
    const orders = [
        desks,
        ...desks.map((lead) => [lead, ...desks.filter((d) => d !== lead)]),
    ];
    for (const ordered of orders) {
        const names = ordered.map((d) => instrumentKindNames(d.kind));
        // A desk's only part is its voice 1: "Trompette 1" says nothing more.
        const voice = voiceRank(part, ordered[0].id) ?? 1;
        for (const index of locales.keys()) {
            const joined = names.map((n) => n[index]).join(', ');
            if (said === bare(joined) || said === bare(`${joined} ${voice}`)) {
                return null;
            }
        }
    }
    return label;
}

/** For each part with desks: its own label, and whether it shows a voice
 *  number on its first desk. The number is only the part's position on the
 *  desk and may not match the voice printed on the sheet. So a desk whose
 *  parts all have their own labels, all different, shows the labels and no
 *  numbers. Any other desk keeps the numbers on all its parts. */
const partMarks = $derived.by(() => {
    const labels = new Map<string, string | null>();
    for (const { part, desks } of partsById.values()) {
        labels.set(part.id, ownLabel(part, desks));
    }
    const marks = new Map<
        string,
        { label: string | null; numbered: boolean }
    >();
    for (const { part, desks } of partsById.values()) {
        const label = labels.get(part.id) ?? null;
        if (desks.length === 0) {
            marks.set(part.id, { label, numbered: false });
            continue;
        }
        const lead = mineFirst(desks)[0].id;
        const deskLabels = [...partsById.values()]
            .filter((other) => other.desks.some((d) => d.id === lead))
            .map((other) => labels.get(other.part.id));
        const named = deskLabels.every((l) => !!l);
        const distinct =
            new Set(deskLabels.map((l) => bare(l ?? ''))).size ===
            deskLabels.length;
        marks.set(part.id, { label, numbered: !(named && distinct) });
    }
    return marks;
});

/** The voice number of a part on a desk, or null when it shows none. */
function rankOn(part: Part, deskId: string): number | null {
    if (partMarks.get(part.id)?.numbered === false) return null;
    return voiceRank(part, deskId);
}

/** The caption of a part: its desks, then its voice number when a desk has
 *  several parts. A part with a label of its own shows the label below, not
 *  the number. A part for no desk of this band, which the reader cannot
 *  open, shows its label, or else its file name. */
function fileCaption(f: { id: string; original_name: string }): string {
    const entry = partsById.get(f.id);
    if (!entry) return f.original_name;
    const { part, desks } = entry;
    if (desks.length === 0) return part.label || part.original_name;
    const ordered = mineFirst(desks);
    // My desk comes first: that is how the reader finds it.
    const names = ordered.map((d) => instrumentKindLabel(d.kind)).join(', ');
    // The number is the voice on the first desk of the caption, as on the pill.
    const rank = rankOn(part, ordered[0].id);
    return rank ? `${names} ${rank}` : names;
}

/** The second line under a part's desk: its own label, such as "Trompette
 *  Sib" or the voice printed on the sheet. */
function partDetail(f: { id: string }): string | null {
    return partMarks.get(f.id)?.label ?? null;
}

/** A part opens in the reader, on its own desk and voice; anything else — an
 *  extra file, or a part written for no instrument the band has — goes out to
 *  whatever the platform hands it to, as attachments do everywhere else. */
function openTile(f: { id: string }): boolean {
    const entry = partsById.get(f.id);
    if (!entry) return false;
    const { part, desks } = entry;
    if (desks.length === 0) return false;
    // Keep the desk already showing when this part is written for it, so
    // tapping a two-instrument part doesn't move the reader off their own.
    const desk = desks.find((d) => d.id === selectedInstrumentId) ?? desks[0];
    partitionInstrument.id = desk.id;
    chosenPart = { partId: part.id, instrumentId: desk.id, pieceId: piece.id };
    openViewer();
    return true;
}

// Offline downloads can be narrowed to one desk, so a piece may well be
// readable (its metadata is cached) while this particular part never landed on
// the device. Say so, rather than handing pdf.js a URL with no network behind
// it. Assume available until proven otherwise: online is the common case.
let activePartLocal = $state(true);
const activePartUrl = $derived(activePart ? apiUrl(activePart.filename) : null);
$effect(() => {
    const url = activePartUrl;
    if (!url || !$offline) {
        activePartLocal = true;
        return;
    }
    let current = true;
    hasFile(url).then((ok) => {
        if (current) activePartLocal = ok;
    });
    return () => {
        current = false;
    };
});

// Neighbor links, shared by the page (swipe/arrows via the layout) and the
// viewer below. In a setlist they carry the context so prev/next follow the
// setlist order and keep ?setlist=&pos=.
function pieceHref(id: string, deltaPos: number): string {
    return scopedPieceHref(
        id,
        setlistCtx ? setlistCtx.position + deltaPos : undefined,
    );
}
// In the library, the neighbours the partitions layout found in the list
// beside the piece, so the reader goes where the swipe does. In a setlist, the
// piece's own, whose position the refreshed copy keeps current. Elsewhere, and
// in a swipe preview (whose neighbours are not the layout's), the piece's own.
const layoutNeighbors = pieceNeighbors();
const fromLayout = $derived(
    preview || setlistCtx ? undefined : layoutNeighbors,
);
const previousHref = $derived(
    fromLayout
        ? fromLayout.previousHref
        : data.previousId
          ? pieceHref(data.previousId, -1)
          : null,
);
const nextHref = $derived(
    fromLayout
        ? fromLayout.nextHref
        : data.nextId
          ? pieceHref(data.nextId, 1)
          : null,
);

// Preload the neighbors' pieces so the full-screen viewer can pre-render
// their sheet during a swipe. The layout preloads the same URLs for the detail
// pane and SvelteKit caches the result, so this is not a second network fetch.
// The same shape this component receives — it is a neighbour's copy of it.
type NeighborData = Props['data'];
/** A neighbour's props, once its piece is loaded. The page opens before its
 *  piece (startDetail), so its load returns where to find the piece. */
async function loadNeighbor(href: string): Promise<NeighborData | null> {
    const result = await preloadData(href);
    if (result.type !== 'loaded' || result.status !== 200) return null;
    const context = result.data as Omit<NeighborData, 'piece' | 'setlist'> & {
        queryKey: QueryKey;
        path: string;
    };
    if (!(await loadDetail(context.queryKey, context.path))) return null;
    const neighbor = queryClient.getQueryData<PieceDetailResponse>(
        context.queryKey,
    );
    return neighbor ? pieceDetailData(context, neighbor) : null;
}

// In the reader, the neighbours are read at their reader address: the
// preload must be of that address to serve the navigation. Opening or
// closing the reader keeps the neighbours already loaded: the address
// changes, not the piece. A preview loads none.
const previousNeighbor = neighborPreview(
    () => (preview ? null : viewerOpen ? readerPreviousHref : previousHref),
    loadNeighbor,
    closedHref,
);
const nextNeighbor = neighborPreview(
    () => (preview ? null : viewerOpen ? readerNextHref : nextHref),
    loadNeighbor,
    closedHref,
);
const prevData = $derived(previousNeighbor.data);
const nextData = $derived(nextNeighbor.data);

// The part URL of a preloaded neighbor, mirroring this detail's own instrument
// / first-voice selection so its sheet pre-renders the part the routed page
// will show — including none at all, when the picked desk is silent there.
function neighborPartUrl(d: NeighborData | null): string | null {
    if (!d) return null;
    const parts = d.piece.parts;
    const instruments = d.instruments;
    const myId = d.musician.primary_instrument_id;
    const available = instruments.filter((inst) =>
        parts.some((p) => p.instrument_ids.includes(inst.id)),
    );
    const sticky = instruments.some((i) => i.id === partitionInstrument.id)
        ? partitionInstrument.id
        : null;
    const instrumentId =
        sticky ??
        available.find((i) => i.id === myId)?.id ??
        available[0]?.id ??
        null;
    if (!instrumentId) return null;
    const part = [...parts]
        .sort(compareVoices)
        .find((p) => p.instrument_ids.includes(instrumentId));
    return part ? apiUrl(part.filename) : null;
}
const prevPartUrl = $derived(neighborPartUrl(prevData));
const nextPartUrl = $derived(neighborPartUrl(nextData));

// The score the reader shows, if it shows one.
const scoreUrl = $derived(activePartLocal ? activePartUrl : null);
// The neighbours' sheets are drawn once the first score is on screen. Drawn at
// the same time, they delayed it by about 800 ms on a mid-range phone. After
// that they stay drawn until the reader closes: a swipe or another voice then
// keeps the sheets already drawn.
let scoreShown = $state(false);
$effect(() => {
    if (!viewerOpen) scoreShown = false;
});
const drawNeighbors = $derived(!scoreUrl || scoreShown);

// Full-page viewer: a native <dialog> opened with showModal() renders in the
// browser top layer, so it covers the whole viewport regardless of ancestor
// transforms/stacking (a plain fixed overlay was offset by such an ancestor)
// and works the same in the web and the Capacitor WebView. The viewer mirrors
// the routed piece: switching tunes (the piece sheet, arrows or keyboard) navigates
// the route and keeps the dialog open, instead of tearing it down.
let viewerOpen = $state(false);
let dialogEl: HTMLDialogElement | undefined = $state();
// Overflow sheet (mobile only): instrument + voice pickers, kept out of the
// toolbar so it stays a single row. Desktop shows those controls inline.
let sheetOpen = $state(false);
let readerOptions: HTMLElement | undefined = $state();

/** The instrument or voice being read. The sheet focuses it on opening. */
function chosenOption(): HTMLElement | null {
    return (
        readerOptions?.querySelector<HTMLElement>(
            '[aria-current="true"], [aria-pressed="true"]',
        ) ?? null
    );
}

// From `expanded` up the bar shows these controls itself, so a wider window
// (a tablet turned) closes the sheet.
const inlineControls = new MediaQuery(TWO_PANES);
$effect(() => {
    if (inlineControls.current) sheetOpen = false;
});
/** The desktop instrument menu, opened from the reader's bar. */
let instrumentMenuOpen = $state(false);
let instrumentButton: HTMLButtonElement | undefined = $state();

// Quick return: the toolbar leaves on the way down the sheet and comes back on
// the first move up, so a part being read has the whole screen without the bar
// having to be dismissed and fetched back by hand. Its height is measured
// rather than assumed — it is one row, but which controls that row holds
// depends on the piece, the desk and the window.
let chromeHidden = $state(false);
let chromeHeight = $state(0);
// Getters rather than values: an action reads its parameters once, when it runs.
const chromeQuickReturn = {
    chromeHeight: () => chromeHeight,
    onChange: (hidden: boolean) => {
        chromeHidden = hidden;
    },
    // A zoom moves the sheet itself, and a mouse drag holds it: the bar must
    // not slide meanwhile, or the sheet would slip under the cursor.
    held: () =>
        sheetZoom.scrolling ||
        (sheetZoom.scroller?.hasAttribute('data-dragging') ?? false),
};

// With a mouse, arrows at mid-height on each side of the sheet go to the
// previous and next piece, like the toolbar's arrows. They show while the
// mouse moves. They fade out 2 s after it stops, so they do not cover the
// staves. On a touch screen, a swipe does the same. Not on a zoomed sheet:
// there, a mouse drag moves the sheet.
const EDGE_ARROWS_LINGER_MS = 2000;
let edgeArrowsShown = $state(false);
let edgeArrowsTimer: ReturnType<typeof setTimeout> | undefined;

/** Show the arrows, and hide them after a while. */
function showEdgeArrows() {
    edgeArrowsShown = true;
    clearTimeout(edgeArrowsTimer);
    edgeArrowsTimer = setTimeout(() => {
        edgeArrowsShown = false;
    }, EDGE_ARROWS_LINGER_MS);
}

/** Show the arrows when the mouse moves. They stay while it is on one. */
function wakeEdgeArrows(event: PointerEvent) {
    if (event.pointerType !== 'mouse') return;
    showEdgeArrows();
    if ((event.target as Element).closest('[data-edge-arrow]')) {
        clearTimeout(edgeArrowsTimer);
    }
}

/** Hide the arrows at once. */
function hideEdgeArrows() {
    clearTimeout(edgeArrowsTimer);
    edgeArrowsShown = false;
}

/** Go to a neighbour from an arrow. The arrow under the mouse may go with the
 *  piece, and no mouse move would then hide the other one. */
function edgeArrowNavigate(href: string | null) {
    void viewerNavigate(href);
    showEdgeArrows();
}

$effect(() => () => clearTimeout(edgeArrowsTimer));

// Zoom: a closer look at a passage. It ends with the sheet: another piece, desk
// or voice opens at the width of the screen again. While zoomed, a horizontal
// drag moves the sheet rather than going to the next piece.
const sheetZoom = new SheetZoom({ enabled: () => !!scoreUrl });
const zoomed = $derived(sheetZoom.zoomed);
$effect.pre(() => {
    void scoreUrl;
    sheetZoom.clear();
});

// Mirror the viewer's open state to the shared store so the detail pane behind
// this top-layer dialog suspends its own (now-invisible) neighbor pre-render.
// The second effect resets on unmount, so leaving the route while the viewer is
// open never leaves the flag stuck true. Only the routed instance owns this —
// the off-screen preview instances have no viewer and must not clobber it.
$effect(() => {
    if (preview) return;
    partitionViewer.open = viewerOpen;
});
$effect(() => {
    if (preview) return;
    return () => {
        partitionViewer.open = false;
    };
});

// The neighbour the swipe has committed to, from the finger lifting until the
// route lands (see SwipeContainer). The toolbar alone reads it: the sheet under
// the reader's eyes is the panel sliding in, so the bar has to name that tune
// rather than the one being left behind. Everything else here — the parts, the
// header, the hrefs — stays on the routed piece until it actually changes.
let committedSide = $state<'previous' | 'next' | null>(null);
const committedData = $derived(
    committedSide === 'previous'
        ? prevData
        : committedSide === 'next'
          ? nextData
          : null,
);
const displayedSetlistCtx = $derived(committedData?.setlist ?? setlistCtx);

/** The piece the toolbar names: the one being read, or the one a swipe has
 *  committed to. */
const displayedPiece = $derived(committedData?.piece ?? piece);

/** A piece the reader can change to. */
interface PieceOption {
    /** The position in a setlist, which can repeat a tune; the piece id in
     *  the library. */
    key: string;
    /** The number shown before the title, in a setlist. */
    number: number | null;
    title: string;
    composer: string | null;
    href: string;
}

// The pieces to change to: the setlist's tunes, or the library. The library
// holds the pieces in the same state as this one: the active ones from an
// active piece, the archived ones from an archived piece. The list is fetched
// when the reader opens, so the sheet opens full. It is only refreshed while the sheet
// is open: the whole library is not fetched again each time the app comes back
// to the front during a reading.
let pieceMenuOpen = $state(false);
let pieceButton: HTMLButtonElement | undefined = $state();
const setlistTunesOptions = $derived(
    setlistCtx ? setlistOptions(fanfareSlug, setlistCtx.id) : null,
);
const libraryOptions = $derived(
    pieceIndexOptions(fanfareSlug, piece.is_active ? 'active' : 'archived'),
);
const setlistTunes = createQuery(() => ({
    ...setlistOptions(fanfareSlug, setlistCtx?.id ?? ''),
    enabled: pieceMenuOpen && !!setlistCtx,
}));
const libraryPieces = createQuery(() => ({
    ...libraryOptions,
    enabled: pieceMenuOpen && !setlistCtx,
}));
/** The query behind the sheet. */
const pieceList = $derived(setlistCtx ? setlistTunes : libraryPieces);
const pieceKey = $derived(
    displayedSetlistCtx
        ? String(displayedSetlistCtx.position)
        : displayedPiece.id,
);

const pieceOptions = $derived.by((): PieceOption[] => {
    if (setlistCtx && setlistTunes.data) {
        return setlistTunes.data.items.map((it) => ({
            key: String(it.position),
            number: it.position + 1,
            title: it.title,
            composer: it.composer,
            href: scopedPieceHref(it.piece_id, it.position),
        }));
    }
    if (!setlistCtx && libraryPieces.data) {
        return libraryPieces.data.map((p) => ({
            key: p.id,
            number: null,
            title: p.title,
            composer: p.composer,
            href: scopedPieceHref(p.id),
        }));
    }
    // Not loaded yet, or offline and never loaded: the piece being read.
    return [
        {
            key: pieceKey,
            number: displayedSetlistCtx
                ? displayedSetlistCtx.position + 1
                : null,
            title: displayedPiece.title,
            composer: displayedPiece.composer,
            href: '',
        },
    ];
});
/** The line under the title: where the piece is in the setlist, or its
 *  composer. */
const pieceContext = $derived(
    displayedSetlistCtx
        ? `${displayedSetlistCtx.name} · ${m.setlists_position({ position: displayedSetlistCtx.position + 1, total: displayedSetlistCtx.size })}`
        : displayedPiece.composer || null,
);

/** Go to the piece picked in the sheet. */
function pickPiece(key: string) {
    const option = pieceOptions.find((o) => o.key === key);
    if (!option?.href) return;
    viewerNavigate(readerHref(option.href));
}

/** The same address with the reader open. */
function readerHref(href: string): string {
    const url = new URL(href, page.url.href);
    url.searchParams.set(READ_PARAM, '1');
    return url.pathname + url.search;
}

// The reader is open while the address carries ?read=1. Opening it adds a
// history entry, and changing piece in it replaces that entry. So back closes
// the reader and goes back to where it was opened, however many pieces were
// read: the list of a play button, or this page.

/** The same address with the reader closed. */
function closedHref(href: string): string {
    const url = new URL(href, page.url.href);
    url.searchParams.delete(READ_PARAM);
    return url.pathname + url.search;
}

// The address this page added the reader's entry over, if it did.
let readerOpenedFrom: string | null = null;

/** Open the reader, with its own history entry. */
function openViewer() {
    if (page.url.searchParams.has(READ_PARAM)) {
        showViewer();
        return;
    }
    readerOpenedFrom = closedHref(page.url.href);
    goto(readerHref(page.url.href), { reset: false });
}

/** Show the reader, once the address says it is open. */
function showViewer() {
    // A failure shows when the sheet opens, which fetches again.
    if (setlistTunesOptions) {
        void queryClient.query(setlistTunesOptions).catch(noop);
    } else {
        void queryClient.query(libraryOptions).catch(noop);
    }
    viewerOpen = true;
    dialogEl?.showModal();
}

function closeViewer() {
    dialogEl?.close();
}

/** The reader was closed: the address no longer says it is open. */
async function onViewerClosed() {
    viewerOpen = false;
    sheetOpen = false;
    instrumentMenuOpen = false;
    pieceMenuOpen = false;
    chromeHidden = false;
    hideEdgeArrows();
    sheetZoom.clear();
    const openedFrom = readerOpenedFrom;
    readerOpenedFrom = null;
    // Closed by its own button or Escape. Closed by back, the address has
    // already lost the flag.
    if (!page.url.searchParams.has(READ_PARAM)) return;
    const here = closedHref(page.url.href);
    await overlaysSettled();
    // Still on the piece it was opened from: the entry below is this page, so
    // the reader's entry goes. Replacing it would leave the page twice in a
    // row, and the next back would seem to do nothing.
    if (openedFrom === here) history.back();
    else goto(here, { replace: true, reset: false });
}

// A play button opens a tune to be read: its link carries ?read=1, and arriving
// on such a URL opens the reader. A setlist's own rows open the piece instead.
function followReadParam() {
    if (preview) return;
    const reading = page.url.searchParams.has(READ_PARAM);
    // Back went past the reader's entry.
    if (viewerOpen && !reading) closeViewer();
    if (viewerOpen || !reading) return;
    // A piece whose parts are written for no desk of this band has nothing to
    // read: the reader would open on its own empty state. Same condition as the
    // header action that offers full screen.
    if (availableInstruments.length === 0) return;
    showViewer();
}

afterNavigate(followReadParam);
// This page mounts once the piece has loaded, which can be after the
// navigation ended: afterNavigate then never runs for it.
onMount(followReadParam);

/** Change piece in the reader. */
async function viewerNavigate(href: string | null) {
    if (!href) return;
    // A sheet that just closed may still hold the entry on top.
    await overlaysSettled();
    goto(href, { replace: true });
}
const readerPreviousHref = $derived(
    previousHref ? readerHref(previousHref) : null,
);
const readerNextHref = $derived(nextHref ? readerHref(nextHref) : null);

// Keyboard navigation inside the viewer (the page's SwipeContainer bows out
// while a modal dialog is open).
$effect(() => {
    if (!viewerOpen) return;
    function onKey(e: KeyboardEvent) {
        // A sheet over the reader takes the keys: its rows sit on top of
        // the piece.
        if (pieceMenuOpen || sheetOpen || instrumentMenuOpen) return;
        // A widget that uses the arrows itself has taken the key.
        if (e.defaultPrevented) return;
        const t = e.target as HTMLElement | null;
        if (
            t &&
            (t.tagName === 'SELECT' ||
                t.tagName === 'INPUT' ||
                t.tagName === 'TEXTAREA')
        ) {
            return;
        }
        // The zoom keys, and the arrows along a zoomed sheet.
        if (sheetZoom.handleKey(e)) return;
        if (e.key === 'ArrowLeft') {
            e.preventDefault();
            viewerNavigate(readerPreviousHref);
        } else if (e.key === 'ArrowRight') {
            e.preventDefault();
            viewerNavigate(readerNextHref);
        }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
});

interface OpenableFile {
    filename: string;
    content_type: string;
    original_name: string;
}

// Native opens the file in the OS default app; the web (desktop) downloads it.
// The label and affordance icon follow suit.
const isNative = Capacitor.isNativePlatform();
const FileActionIcon = isNative ? ExternalLink : Download;
const fileActionLabel = $derived(
    isNative ? m.partitions_open() : m.common_download(),
);

/** The files on their way to the device: the button of the part shown waits
 *  while its own is. */
const openingFiles = new Pending();

async function handleOpen(f: OpenableFile) {
    try {
        await openingFiles.run(f.filename, () =>
            openFile(apiUrl(f.filename), {
                mimeType: f.content_type,
                fileName: f.original_name,
            }),
        );
    } catch {
        toaster.error({ description: m.partitions_openFailed() });
    }
}

const editHref = $derived(
    `/fanfare/${fanfareSlug}/partitions/${piece.id}/edit`,
);

// Header actions: read on the desk already picked (everyone), then the piece's
// edit (author and board). Tapping a tile opens the reader too, but on that
// part — this one asks for no aim and is the way in when the grid has scrolled
// away. Getting at the file itself lives in the reader, the only place that
// says which part is on screen. Deleting the piece lives in the edit page:
// reading and destroying are different intents.
const detailActions = $derived.by(() => {
    const actions: HeaderAction[] = [];
    if (availableInstruments.length > 0) {
        actions.push({
            // The same icon and word as the play buttons of a setlist: they
            // all open this reader.
            icon: Play,
            label: m.setlists_play(),
            onclick: () => openViewer(),
            // The whole point of keeping the library offline: a part on this
            // device opens without a network.
            offlineSafe: true,
        });
    }
    actions.push({
        icon: Share2,
        label: m.partitions_sharePiece(),
        onclick: () =>
            shareThing({
                slug: fanfareSlug,
                kind: 'piece',
                id: piece.id,
                code: piece.share_code,
                title: [piece.title, piece.composer].filter(Boolean).join(', '),
            }),
        // Works offline: the code is in the copy the app keeps.
        offlineSafe: true,
    });
    if (piece.can_edit) {
        actions.push({ icon: Pencil, label: m.common_edit(), href: editHref });
    }
    return actions;
});
</script>

<svelte:head>
	{#if !preview}
		<title>{piece.title} - {data.fanfare.name} - Fanfaron.app</title>
	{/if}
</svelte:head>

{#if !preview || committed}
	<PageHeader title={piece.title} titleSuffix={piece.composer} badge={piece.is_active ? null : m.partitions_archivedBadge()} {subtitle} actions={detailActions} backHref={backHref} />
{/if}

<section class="space-y-5">
	<!-- The band's notes come first: what to know before reading a part. -->
	{#if piece.notes}
		<Markdown content={piece.notes} class="text-sm" />
	{/if}
	<!-- One list per kind, each under a heading: the parts open in the reader,
	     the other files in whatever opens them. The list carries the same name
	     for screen readers, which otherwise meet a bare row of buttons. -->
	{#if sortedParts.length > 0 || otherFiles.length > 0}
		{#snippet deskBadge(file: { id: string })}
			<!-- The desks a part is written for, one disc each, two at most, the
			     reader's own first: the caption below names them all. The voice
			     number on the first desk joins its disc, which then grows into a
			     pill. -->
			{@const entry = partsById.get(file.id)}
			{@const all = entry?.desks ?? []}
			{@const desks = mineFirst(all)}
			{@const voice = entry && desks.length > 0 ? rankOn(entry.part, desks[0].id) : null}
			{#each desks.slice(0, 2) as desk, index (desk.id)}
				<span class="flex h-7 min-w-7 items-center justify-center gap-0.5 rounded-full border border-surface-200-800 bg-surface-50-950 shadow-sm {index === 0 && voice !== null ? 'pl-1.5 pr-2' : ''}">
					<InstrumentIcon kind={desk.kind} size={16} />
					{#if index === 0 && voice !== null}
						<span class="text-xs font-bold tabular-nums">{voice}</span>
					{/if}
				</span>
			{/each}
			{#if desks.length > 2}
				<span class="flex size-7 items-center justify-center rounded-full border border-surface-200-800 bg-surface-50-950 text-xs font-semibold shadow-sm">+{desks.length - 2}</span>
			{/if}
		{/snippet}
		{#if sortedParts.length > 0}
			<div>
				<h2 class="text-xs font-semibold uppercase tracking-wider text-surface-500 mb-1">{m.partitions_parts()}</h2>
				<AttachmentGrid layout="list" attachments={sortedParts} label={m.partitions_parts()} caption={fileCaption} detail={partDetail} onopen={openTile} badge={deskBadge} viewerTitle={piece.title} />
			</div>
		{/if}
		{#if otherFiles.length > 0}
			<div>
				<h2 class="text-xs font-semibold uppercase tracking-wider text-surface-500 mb-1">{m.partitions_otherFiles()}</h2>
				<AttachmentGrid layout="list" attachments={otherFiles} label={m.partitions_otherFiles()} viewerTitle={piece.title} />
			</div>
		{/if}
	{:else}
		<p class="text-surface-500 text-sm">{m.partitions_noFiles()}</p>
	{/if}
</section>

{#if !preview && piece.can_edit}
	<Fab href={editHref} label={m.common_edit()}>
		{#snippet icon()}
			<Pencil size={24} />
		{/snippet}
	</Fab>
{/if}

{#if !preview}
	<dialog
		bind:this={dialogEl}
		onclose={onViewerClosed}
		class="reader-dialog bg-surface-50-950"
		aria-label={piece.title}
	>
		{#if viewerOpen}
			<!-- `expanded:` throughout the viewer chrome below, but not for the
			     usual reason: this is a top-layer <dialog>, so it spans the whole
			     window and knows nothing about panes. The threshold is only
			     asking whether a loaded horizontal toolbar — arrows, piece title,
			     instrument button, one button per voice — fits, and 840 is where
			     it does. Don't move it to `medium:` for consistency's sake. -->
			<div class="relative flex flex-col h-full pt-[var(--sai-top)] pb-[var(--sai-bottom)] pl-[var(--sai-left)] pr-[var(--sai-right)]">
				<!-- The toolbar rides in the flow rather than over the sheet: the room
				     it gives up when it leaves goes to the scroll port below, so a bar
				     on its way back pushes the staves down instead of covering the ones
				     being read. The wrapper is what clips it — its own height follows
				     the negative margin, so nothing of the bar is ever drawn across the
				     safe-area inset above it. Focus brings it back on its own: a bar off
				     screen is still in the tab order, and the reader who reaches it that
				     way never scrolled anywhere. -->
				<div class="shrink-0 overflow-hidden">
					<div
						bind:offsetHeight={chromeHeight}
						onfocusin={() => { chromeHidden = false; }}
						class="reader-toolbar flex items-center gap-2 px-3 py-2 pointer-coarse:py-1 border-b border-surface-200-800"
						style:--chrome-offset="{chromeHidden ? -chromeHeight : 0}px"
					>
						<button
							type="button"
							onclick={closeViewer}
							aria-label={m.partitions_exitFullscreen()}
							class="shrink-0 rounded p-2.5 pointer-coarse:p-3 text-surface-500 transition-colors hover:bg-surface-100-900"
						>
							<X size={20} />
						</button>

						<!-- The piece being read, and where it is: a tap opens the list
						     to change it. From `expanded` up, arrows on each side step
						     through it; on a phone, a swipe does. The button keeps one
						     width from `expanded` up, so the arrows stay in place from
						     one piece to the next. -->
						<div class="flex flex-1 expanded:flex-initial items-center gap-0.5 min-w-0">
							<button
								type="button"
								onclick={() => viewerNavigate(readerPreviousHref)}
								disabled={!previousHref}
								aria-label={m.common_previous()}
								class="hidden expanded:inline-flex shrink-0 rounded p-2.5 pointer-coarse:p-3 text-surface-500 transition-colors hover:bg-surface-100-900 disabled:pointer-events-none disabled:opacity-30"
							>
								<ChevronLeft size={20} />
							</button>
							<button
								bind:this={pieceButton}
								type="button"
								aria-haspopup="dialog"
								aria-expanded={pieceMenuOpen}
								onclick={() => { pieceMenuOpen = true; }}
								class="min-w-0 flex-1 expanded:flex-initial expanded:w-80 flex items-center gap-1.5 rounded-lg px-2 py-1 min-h-11 text-left transition-colors hover:bg-surface-100-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-700-300"
							>
								<span class="min-w-0 expanded:flex-1 flex flex-col">
									<span class="truncate text-sm font-semibold">{displayedPiece.title}</span>
									{#if pieceContext}
										<span class="truncate text-xs text-surface-500">{pieceContext}</span>
									{/if}
								</span>
								<ChevronDown size={16} class="shrink-0 text-surface-500" aria-hidden="true" />
								<!-- Added to the name rather than an aria-label, which would
								     replace the title on screen (WCAG 2.5.3). -->
								<span class="sr-only">{m.partitions_changePiece()}</span>
							</button>
							<button
								type="button"
								onclick={() => viewerNavigate(readerNextHref)}
								disabled={!nextHref}
								aria-label={m.common_next()}
								class="hidden expanded:inline-flex shrink-0 rounded p-2.5 pointer-coarse:p-3 text-surface-500 transition-colors hover:bg-surface-100-900 disabled:pointer-events-none disabled:opacity-30"
							>
								<ChevronRight size={20} />
							</button>
						</div>
						<!-- Mounted inside the reader's dialog, so it shows above it. On a
						     phone it slides down from the top, like the bar that opens it.
						     On a wide window it opens as a menu under its button. -->
						<PickerSheet
							bind:open={pieceMenuOpen}
							title={m.partitions_changePiece()}
							description={displayedSetlistCtx ? `${displayedSetlistCtx.name} · ${m.setlists_tuneCount({ count: displayedSetlistCtx.size })}` : undefined}
							groups={[{ items: pieceOptions }]}
							value={pieceKey}
							itemId={(option) => option.key}
							itemLabel={(option) => option.title}
							itemSearch={(option) => `${option.title} ${option.composer ?? ''}`}
							placeholder={m.partitions_searchPieces()}
							retry={pieceList.isError && !pieceList.data ? () => pieceList.refetch() : undefined}
							onpick={pickPiece}
							target={dialogEl}
							edge="top"
							anchor={() => pieceButton ?? null}
						>
							{#snippet item(option, chosen)}
								<span class="flex items-center gap-3">
									{#if option.number !== null}
										<span class="w-5 shrink-0 text-right text-sm tabular-nums text-surface-500">{option.number}</span>
									{/if}
									<span class="min-w-0 flex-1">
										<span class="block truncate text-sm {chosen ? 'font-semibold' : ''}">{option.title}</span>
										{#if option.composer}
											<span class="block truncate text-xs text-surface-500">{option.composer}</span>
										{/if}
									</span>
								</span>
							{/snippet}
						</PickerSheet>

						<span class="hidden expanded:block flex-1"></span>

						<!-- Desktop: instrument + voice inline (no bloat on wide screens). The
						     instrument opens a menu under its button, mounted inside the
						     reader's dialog so it shows above it. -->
						{#if availableInstruments.length > 0}
							<button
								bind:this={instrumentButton}
								type="button"
								aria-haspopup="dialog"
								aria-expanded={instrumentMenuOpen}
								onclick={() => { instrumentMenuOpen = true; }}
								class="hidden expanded:inline-flex max-w-[16rem] h-10 items-center gap-1.5 rounded px-2 text-sm text-surface-500 transition-colors hover:bg-surface-100-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-700-300"
							>
								<InstrumentIcon kind={selectedInstrument?.kind ?? null} size={18} />
								{#if selectedInstrument}
									<span class="truncate">{instrumentKindLabel(selectedInstrument.kind)}</span>
								{/if}
								<ChevronDown size={16} aria-hidden="true" />
								<!-- Added to the name rather than an aria-label, which would
								     replace the desk on screen (WCAG 2.5.3). -->
								<span class="sr-only">{m.partitions_changeInstrument()}</span>
							</button>
							<InstrumentSheet
								bind:open={instrumentMenuOpen}
								title={m.partitions_changeInstrument()}
								instruments={instrumentOptions.filter((i) => !otherIds.has(i.id))}
								others={instrumentOptions.filter((i) => otherIds.has(i.id))}
								value={selectedInstrumentId}
								mine={myInstrumentId}
								onpick={(id) => { partitionInstrument.id = id; }}
								target={dialogEl}
								anchor={() => instrumentButton ?? null}
							/>
						{/if}

						{#if selectedParts.length > 1}
							<div class="hidden expanded:flex gap-1">
								{#each selectedParts as part, i (part.id)}
									<button
										type="button"
										aria-pressed={activePart?.id === part.id}
										class="btn btn-sm h-10 rounded-full {activePart?.id === part.id ? 'preset-filled-primary-500' : 'preset-tonal'}"
										onclick={() => pickVoice(part.id)}
									>
										{part.label || m.partitions_voice({ n: i + 1 })}
									</button>
								{/each}
							</div>
						{/if}

						<!-- Mobile: instrument + voice move into a sheet. Not an overflow ⋮,
						     which would promise a menu of actions when all this holds is which
						     part is being read — hence the icon of the desk being read, a note
						     when there is none. The desk's name joins it as soon as the bar has
						     room, because a sticky pick is no longer necessarily the reader's
						     own and nothing else on screen says which one is showing. -->
						{#if instrumentOptions.length > 1 || selectedParts.length > 1}
							<button
								type="button"
								aria-haspopup="dialog"
								aria-expanded={sheetOpen}
								onclick={() => { sheetOpen = true; }}
								class="expanded:hidden shrink-0 flex items-center gap-1.5 rounded p-2.5 pointer-coarse:p-3 text-surface-500 transition-colors hover:bg-surface-100-900"
							>
								<InstrumentIcon kind={selectedInstrument?.kind ?? null} size={20} />
								{#if selectedInstrument}
									<span class="hidden medium:inline text-sm">{instrumentKindLabel(selectedInstrument.kind)}</span>
								{/if}
								<!-- Spelled out rather than an aria-label, which would replace the
								     instrument name instead of adding to it (WCAG 2.5.3). -->
								<span class="sr-only">{m.partitions_viewerOptions()}</span>
							</button>
						{/if}

						{#if scoreUrl}
							<ZoomControls zoom={sheetZoom} />
						{/if}

						<!-- The way to the file itself, now that the piece page shows the
						     parts rather than reads them: here is the one place that names
						     the part on screen, so here is where printing it, annotating it
						     elsewhere or saving it belongs. -->
						{#if activePart}
							<button
								type="button"
								onclick={() => handleOpen(activePart)}
								aria-label={fileActionLabel}
								aria-busy={openingFiles.has(activePart.filename) || undefined}
								class="shrink-0 rounded p-2.5 pointer-coarse:p-3 text-surface-500 transition-colors hover:bg-surface-100-900"
							>
								<PendingSpinner pending={openingFiles.has(activePart.filename)} size={20}><FileActionIcon size={20} /></PendingSpinner>
							</button>
						{/if}
					</div>
				</div>
				<!-- The grey block is a placeholder for a sheet still loading, so it
				     must not stand in for a piece that has no part for the picked
				     desk: that one says so, exactly as it will once the swipe lands. -->
				{#snippet sheetPlaceholder()}
					<div class="w-full bg-surface-200-800 aspect-[1/1.414] expanded:rounded-lg"></div>
				{/snippet}
				{#snippet prevSheet()}
					<div class="h-full overflow-y-auto expanded:p-6">
						{#if prevPartUrl}
							{#if drawNeighbors}
								<PdfViewer url={prevPartUrl} flush />
							{:else}
								{@render sheetPlaceholder()}
							{/if}
						{:else if prevData}
							<p class="text-surface-500 text-sm p-3 expanded:p-0">{m.partitions_noPartForInstrument()}</p>
						{:else}
							{@render sheetPlaceholder()}
						{/if}
					</div>
				{/snippet}
				{#snippet nextSheet()}
					<div class="h-full overflow-y-auto expanded:p-6">
						{#if nextPartUrl}
							{#if drawNeighbors}
								<PdfViewer url={nextPartUrl} flush />
							{:else}
								{@render sheetPlaceholder()}
							{/if}
						{:else if nextData}
							<p class="text-surface-500 text-sm p-3 expanded:p-0">{m.partitions_noPartForInstrument()}</p>
						{:else}
							{@render sheetPlaceholder()}
						{/if}
					</div>
				{/snippet}
				<div class="relative flex-1 min-h-0" onpointermove={wakeEdgeArrows} onpointerleave={hideEdgeArrows}>
					<SwipeContainer previousHref={readerPreviousHref} nextHref={readerNextHref} previous={prevSheet} next={nextSheet} bleed={false} fill eager replace disabled={zoomed} bind:committedSide>
						<div
							bind:this={sheetZoom.scroller}
							class="h-full overflow-y-auto expanded:p-6 {zoomed ? 'cursor-grab select-none data-dragging:cursor-grabbing' : ''}"
							use:quickReturn={chromeQuickReturn}
							use:zoomGestures={sheetZoom.gestures}
							use:dragToScroll={{ enabled: zoomed }}
						>
							{#if scoreUrl}
								<PdfViewer url={scoreUrl} flush zoom={sheetZoom.level} scroller={sheetZoom.scroller} onsettled={() => (scoreShown = true)} />
							{:else if activePart}
								<p class="text-surface-500 text-sm p-3 expanded:p-0">{m.offline_unavailable()}</p>
							{:else}
								<p class="text-surface-500 text-sm p-3 expanded:p-0">{m.partitions_noPartForInstrument()}</p>
							{/if}
						</div>
					</SwipeContainer>
					<!-- Out of the tab order and hidden from screen readers: the
					     toolbar's arrows and the arrow keys do the same. A click does
					     not focus them, or Space would go to another piece. -->
					{#if previousHref && !zoomed}
						<button
							type="button"
							data-edge-arrow="previous"
							tabindex="-1"
							aria-hidden="true"
							onmousedown={(event) => event.preventDefault()}
							onclick={() => edgeArrowNavigate(readerPreviousHref)}
							class="reader-edge-arrow left-3"
							class:reader-edge-arrow-shown={edgeArrowsShown}
						>
							<ChevronLeft size={28} />
						</button>
					{/if}
					{#if nextHref && !zoomed}
						<button
							type="button"
							data-edge-arrow="next"
							tabindex="-1"
							aria-hidden="true"
							onmousedown={(event) => event.preventDefault()}
							onclick={() => edgeArrowNavigate(readerNextHref)}
							class="reader-edge-arrow right-6"
							class:reader-edge-arrow-shown={edgeArrowsShown}
						>
							<ChevronRight size={28} />
						</button>
					{/if}
				</div>
			</div>

			<!-- Instrument and voice (phone). Mounted inside the reader's dialog, so
			     it shows above it. It slides down from the top, like the bar that
			     opens it. -->
			<Sheet
				bind:open={sheetOpen}
				title={m.partitions_viewerOptions()}
				description={displayedSetlistCtx ? `${displayedSetlistCtx.name}, ${m.setlists_position({ position: displayedSetlistCtx.position + 1, total: displayedSetlistCtx.size })}` : undefined}
				edge="top"
				bleed
				target={dialogEl}
				initialFocusEl={chosenOption}
			>
				<div bind:this={readerOptions}>
					{#if instrumentOptions.length > 1}
						<h3 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400 px-4 pb-2">{m.partitions_instruments()}</h3>
						<!-- The rows of the instrument sheet, so a desk is picked the
						     same way everywhere. -->
						<div class="flex flex-col">
							{#each instrumentOptions as inst, i (inst.id)}
								{@const chosen = selectedInstrumentId === inst.id}
								{#if otherIds.has(inst.id) && !otherIds.has(instrumentOptions[i - 1]?.id ?? '')}
									<h3 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400 px-4 pt-4 pb-2">{m.partitions_otherInstruments()}</h3>
								{/if}
								<button
									type="button"
									aria-current={chosen ? 'true' : undefined}
									onclick={() => { partitionInstrument.id = inst.id; sheetOpen = false; }}
									class="relative row-press flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-surface-200-800"
								>
									<span class="min-w-0 flex-1"><InstrumentRow kind={inst.kind} mine={inst.id === myInstrumentId} /></span>
									{#if chosen}
										<Check size={16} class="shrink-0 text-primary-800-200" />
									{/if}
								</button>
							{/each}
						</div>
					{/if}

					{#if selectedParts.length > 1}
						<h3 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400 px-4 pb-2 {instrumentOptions.length > 1 ? 'pt-4' : ''}">{m.partitions_voices()}</h3>
						<div class="flex flex-wrap gap-2 px-4">
							{#each selectedParts as part, i (part.id)}
								<button
									type="button"
									aria-pressed={activePart?.id === part.id}
									class="btn btn-sm pointer-coarse:h-10 rounded-full {activePart?.id === part.id ? 'preset-filled-primary-500' : 'preset-tonal'}"
									onclick={() => { pickVoice(part.id); sheetOpen = false; }}
								>
									{part.label || m.partitions_voice({ n: i + 1 })}
								</button>
							{/each}
						</div>
					{/if}
				</div>
			</Sheet>
		{/if}
	</dialog>
{/if}

<style>
	.reader-dialog {
		width: 100vw;
		max-width: 100vw;
		height: 100dvh;
		max-height: 100dvh;
		margin: 0;
		padding: 0;
		border: 0;
		overflow: hidden;
	}

	/* 200ms is the swipe between pieces, the only other motion in this dialog. */
	.reader-toolbar {
		margin-top: var(--chrome-offset, 0);
		transition: margin-top 200ms ease-out;
	}

	@media (prefers-reduced-motion: reduce) {
		.reader-toolbar {
			transition: none;
		}
	}

	/* The arrows on each side of the sheet, for a mouse only. They fade in and
	   out without moving. The right one stays clear of the scrollbar. */
	.reader-edge-arrow {
		position: absolute;
		top: 50%;
		translate: 0 -50%;
		z-index: 10;
		display: none;
		place-items: center;
		width: 3rem;
		height: 3rem;
		border-radius: 9999px;
		color: var(--color-surface-950-50);
		background: color-mix(in oklch, var(--color-surface-50-950) 85%, transparent);
		box-shadow: 0 1px 4px rgb(0 0 0 / 0.25);
		opacity: 0;
		pointer-events: none;
		transition: opacity 200ms ease-out;
	}
	@media (hover: hover) and (pointer: fine) {
		.reader-edge-arrow {
			display: grid;
		}
	}
	.reader-edge-arrow-shown {
		opacity: 1;
		pointer-events: auto;
	}
	.reader-edge-arrow:hover {
		background: var(--color-surface-50-950);
	}

	.reader-dialog::backdrop {
		background: var(--color-surface-950);
	}
</style>
