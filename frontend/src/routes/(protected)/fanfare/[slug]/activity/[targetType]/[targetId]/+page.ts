import { error, redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import { ALL_SCOPE } from '#lib/nav.ts';
import {
    ApiError,
    ensureDetail,
    fetchDetail,
    qk,
    startDetail,
} from '#lib/query.ts';
import { auth, userFanfares } from '#lib/stores/auth.ts';
import { navigating } from '$app/state';

// Polymorphic detail for a feed item: dispatch on target_type and mirror the
// per-section detail loaders (same query keys, so the cache is shared with the
// section views) so the section's own +page.svelte can render the result
// unchanged inside the activity pane. Neighbours (prev/next) are dropped on
// purpose — the feed has no linear order to page through.
export async function load({
    params,
    url,
}: {
    params: { slug: string; targetType: string; targetId: string };
    url: URL;
}) {
    const scopeSlug =
        params.slug === ALL_SCOPE ? url.searchParams.get('f') : params.slug;
    const scope = scopeSlug ?? '';
    const back = `/fanfare/${params.slug}/activity`;
    const { targetType, targetId } = params;

    /** The detail, or a redirect to the feed when the server refuses it.
     *  `cached` serves a cached copy at once, as the section route does. */
    async function fetchOr(
        queryKey: readonly unknown[],
        path: string,
        cached = false,
        // biome-ignore lint/suspicious/noExplicitAny: mirrors the previous loader shape
    ): Promise<any> {
        try {
            return await (cached ? ensureDetail : fetchDetail)(queryKey, path);
        } catch (e) {
            if (e instanceof ApiError) throw redirect(302, back);
            throw error(503, 'offline');
        }
    }

    if (targetType === 'event') {
        // Same key as the events route: the event page opens at once and
        // shows a skeleton until it lands, or leaves when it is gone.
        const queryKey = qk.event(scope, targetId);
        const path = `/api/fanfare/${scopeSlug}/events/${targetId}`;
        await startDetail(queryKey, path, {
            wait: navigating.type === 'popstate',
        });
        return {
            kind: 'event' as const,
            queryKey,
            path,
            eventId: targetId,
        };
    }

    if (targetType === 'expense') {
        const queryKey = qk.expense(scope, targetId);
        const path = `/api/fanfare/${scopeSlug}/expenses/${targetId}`;
        const expense = await fetchOr(queryKey, path, true);
        return {
            kind: 'expense' as const,
            queryKey,
            path,
            expense,
            previousId: null,
            nextId: null,
        };
    }

    if (targetType === 'piece') {
        // Same key as the partitions route: the piece page opens at once and
        // shows a skeleton until it lands, or leaves when it is gone.
        const queryKey = qk.piece(scope, targetId);
        const path = `/api/fanfare/${scopeSlug}/pieces/${targetId}`;
        await startDetail(queryKey, path, {
            wait: navigating.type === 'popstate',
        });
        return {
            kind: 'piece' as const,
            queryKey,
            path,
            pieceId: targetId,
        };
    }

    if (targetType === 'announcement') {
        const queryKey = qk.announcement(scope, targetId);
        const path = `/api/fanfare/${scopeSlug}/announcements/${targetId}`;
        const announcement = await fetchOr(queryKey, path, true);
        return {
            kind: 'announcement' as const,
            queryKey,
            path,
            announcement,
            neighbors: Promise.resolve({ previous: null, next: null }),
        };
    }

    if (targetType === 'invitation') {
        // The invitation is one of the account's bands, by its slug: one it
        // is invited into, or one whose board invites it. This
        // runs alongside the layout's sign-in check: on a reload, the bands
        // are not loaded yet, so it waits for them (at once when they are).
        // Answered or withdrawn, the invitation leads back to the feed.
        await auth.check();
        const fanfare = get(userFanfares).find(
            (f) =>
                f.slug === targetId && (f.is_pending || !!f.board_invitation),
        );
        if (!fanfare) throw redirect(302, back);
        return { kind: 'invitation' as const, slug: targetId, back };
    }

    throw redirect(302, back);
}
