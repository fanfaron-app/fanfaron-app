// Navigation helpers shared by the app nav and the redirects. A "scope" is
// either a fanfare slug (mono) or the reserved value "all" (aggregated across
// every band). URLs follow /fanfare/{scope}/{section}.

export const ALL_SCOPE = 'all';

export type Scope = string;

export const SECTIONS = [
    'activity',
    'announcements',
    'events',
    'partitions',
    'expenses',
] as const;

export type Section = (typeof SECTIONS)[number];

const UUID_RE =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** URL for a section within a given scope. */
export function sectionHref(scope: Scope, section: Section): string {
    return `/fanfare/${scope}/${section}`;
}

/** URL for a neighbor detail (prev/next swipe target) within the active scope.
 *  In the aggregated scope the target band is carried back as ?f so the detail
 *  loader can resolve it; any extra query params (filters, setlist context) are
 *  preserved. */
export function neighborHref(
    section: string,
    id: string,
    opts: { isAll: boolean; slug: string; params?: URLSearchParams },
): string {
    const base = `/fanfare/${opts.isAll ? ALL_SCOPE : opts.slug}/${section}/${id}`;
    const params = new URLSearchParams();
    if (opts.isAll && opts.slug) params.set('f', opts.slug);
    for (const [k, v] of opts.params ?? []) params.append(k, v);
    const qs = params.toString();
    return qs ? `${base}?${qs}` : base;
}

/** Query flag of the piece detail: the full-screen reader is open. A link
 *  with it opens the reader, a reload reads again, and the flag goes when the
 *  reader closes. */
export const READ_PARAM = 'read';

/** URL for reading a setlist tune, within the active scope (?f carries the band
 *  in the aggregated view) and carrying the reading position so prev/next
 *  follow the setlist order. `read` opens the reader on arrival: entering a
 *  setlist is playing it, not browsing it. */
export function setlistTuneHref(opts: {
    isAll: boolean;
    slug: string;
    pieceId: string;
    setlistId: string;
    position: number;
    read?: boolean;
}): string {
    const scope = opts.isAll ? ALL_SCOPE : opts.slug;
    const params = new URLSearchParams();
    if (opts.isAll) params.set('f', opts.slug);
    params.set('setlist', opts.setlistId);
    params.set('pos', String(opts.position));
    if (opts.read) params.set(READ_PARAM, '1');
    return `/fanfare/${scope}/partitions/${opts.pieceId}?${params}`;
}

/** Where a setlist opens. In "all" scope the band comes from ?f. With `read`,
 *  it opens its first tune full-screen instead; with `edit`, its edit page. */
export function setlistHref(opts: {
    isAll: boolean;
    slug: string;
    setlistId: string;
    read?: boolean;
    edit?: boolean;
}): string {
    const scope = opts.isAll ? ALL_SCOPE : opts.slug;
    const params = new URLSearchParams();
    if (opts.isAll) params.set('f', opts.slug);
    if (opts.read) params.set(READ_PARAM, '1');
    const query = params.size > 0 ? `?${params}` : '';
    const page = opts.edit ? '/edit' : '';
    return `/fanfare/${scope}/partitions/setlists/${opts.setlistId}${page}${query}`;
}

/** A band as the scope helpers see it. `role` is absent from profiles cached by
 *  an older build, which then read as on the line-up — the pre-guest behaviour. */
export interface ScopeBand {
    slug: string;
    role?: string;
    is_demo?: boolean;
}

/** Whether the user plays in this band. The aggregated scope covers these only:
 *  a guest keeps full access to their band, but reads it one at a time rather
 *  than having it drown the bands they actually play in. The demo band counts,
 *  so that a musician of one band sees what the views of all bands do. */
export function onRoster(fanfare: ScopeBand): boolean {
    return fanfare.role !== 'GUEST';
}

/** Whether a band counts in the views of all bands: a band the user belongs
 *  to, as a guest too, the demo too. */
export function inAggregate(
    fanfare: ScopeBand & { is_pending: boolean },
): boolean {
    return !fanfare.is_pending;
}

/** The default scope: "all" once the user plays in more than one band, the
 *  demo counted, that single band when they play in one, and — when they are a
 *  guest everywhere — their first band, since the aggregated scope would have
 *  nothing to show. A real band, a guest one too, comes before the demo. */
export function defaultScope(fanfares: ScopeBand[]): Scope {
    const roster = fanfares.filter(onRoster);
    if (roster.length > 1) return ALL_SCOPE;
    const single =
        roster.find((f) => !f.is_demo) ??
        fanfares.find((f) => !f.is_demo) ??
        roster[0];
    return single?.slug ?? ALL_SCOPE;
}

/** Landing page after auth or band creation, honoring the mono/all rule:
 *  exactly one active band → that band (so Settings stays reachable), otherwise
 *  the aggregated feed. An account with no band of its own, the demo aside,
 *  goes to /start, which shows its invitations and leads back to the demo. */
export function homeHref(fanfares: ScopeBand[]): string {
    if (!fanfares.some((f) => !f.is_demo)) return '/start';
    return sectionHref(defaultScope(fanfares), 'activity');
}

/** Active scope from the URL, falling back to the default when the path carries
 *  no band slug (e.g. /settings, /about). */
export function resolveScope(pathname: string, fanfares: ScopeBand[]): Scope {
    const match = pathname.match(/^\/fanfare\/([^/]+)/);
    return match ? match[1] : defaultScope(fanfares);
}

// Section sub-routes (tabs) that also exist in the aggregated scope, so a scope
// switch keeps them rather than collapsing to the section root. Exported for
// the view transitions, which must read a tab as a sibling and not a descent.
export const SECTION_SUBROUTES = new Set([
    'partitions/setlists',
    'expenses/by-musician',
    'expenses/by-event',
]);

/** Switch scope while keeping the current section — and its tab, when that tab
 *  has an aggregated form. Any trailing detail id is dropped so switching lands
 *  on the tab (or section) root rather than a dead path.
 *
 *  The filters do not follow, as each scope keeps its own. */
export function scopeHref(scope: Scope, pathname: string): string {
    const match = pathname.match(/^\/fanfare\/[^/]+\/(.+)$/);
    if (!match) return sectionHref(scope, 'activity');
    const segments = match[1].split('/');
    const safe: string[] = [];
    let strippedId = false;
    for (const s of segments) {
        if (UUID_RE.test(s)) {
            strippedId = true;
            break;
        }
        safe.push(s);
    }
    if (scope === ALL_SCOPE) {
        // Keep a known aggregated sub-route (a tab); otherwise the aggregated
        // scope only has the top-level sections, so collapse to the section
        // root — or to the home when there is none.
        const sub = safe.join('/');
        if (SECTION_SUBROUTES.has(sub)) return `/fanfare/${ALL_SCOPE}/${sub}`;
        const section = safe[0];
        return (SECTIONS as readonly string[]).includes(section)
            ? sectionHref(ALL_SCOPE, section as Section)
            : sectionHref(ALL_SCOPE, 'activity');
    }
    // A detail container like "expenses/by-event/<id>" collapses to its tab
    // root; a tab route (e.g. partitions/setlists) is itself a real page, so
    // keep it rather than popping to the section root.
    if (
        strippedId &&
        safe.length > 1 &&
        !SECTION_SUBROUTES.has(safe.join('/'))
    ) {
        safe.pop();
    }
    return `/fanfare/${scope}/${safe.join('/') || 'activity'}`;
}

/** One entry of a band switcher: the aggregated scope, or one band. */
export interface ScopeEntry<B extends ScopeBand> {
    scope: Scope;
    href: string;
    current: boolean;
    /** The band, or null for "All my bands". */
    band: B | null;
}

/** The entries of a band switcher, in order. "All my bands" comes first, when the
 *  user plays in more than one band. Every band follows, guest bands too. Each
 *  link keeps the current section, as scopeHref does. */
export function scopeEntries<B extends ScopeBand>(
    bands: B[],
    scope: Scope,
    pathname: string,
): ScopeEntry<B>[] {
    const entry = (target: Scope, band: B | null): ScopeEntry<B> => ({
        scope: target,
        href: scopeHref(target, pathname),
        current: target === scope,
        band,
    });
    // The demo band comes last, after the real ones.
    const ordered = [
        ...bands.filter((band) => !band.is_demo),
        ...bands.filter((band) => band.is_demo),
    ];
    const entries = ordered.map((band) => entry(band.slug, band));
    return bands.filter(onRoster).length > 1
        ? [entry(ALL_SCOPE, null), ...entries]
        : entries;
}

/**
 * Where "back" goes from the root error page.
 *
 * That page has replaced the whole app, and it is reached with no params — Kit
 * builds its branch with an empty set, deliberately — so the path is the only
 * thing left that knows which band we were in. `scopeHref` already answers
 * "which list does this detail belong to", tab rules and trailing ids included,
 * so this only adds the two cases it has no reason to know about: a path
 * outside a band, and a path that resolves to itself. The latter is the point of
 * the whole function — the page we are on has just failed, and offline it will
 * fail again for the same reason.
 */
export function errorBackHref(pathname: string): string {
    const match = pathname.match(/^\/fanfare\/([^/]+)\//);
    if (!match) return '/';
    const href = scopeHref(match[1], pathname);
    return href === pathname ? '/' : href;
}
