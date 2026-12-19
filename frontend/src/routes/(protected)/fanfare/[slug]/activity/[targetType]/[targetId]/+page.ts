import { redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import { ALL_SCOPE } from '#lib/nav.ts';
import { qk, startDetail } from '#lib/query.ts';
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
        // Same key as the expenses route: the claim page opens at once and
        // shows what the list knew until it lands, or leaves when it is gone.
        const queryKey = qk.expense(scope, targetId);
        const path = `/api/fanfare/${scopeSlug}/expenses/${targetId}`;
        await startDetail(queryKey, path, {
            wait: navigating.type === 'popstate',
        });
        return {
            kind: 'expense' as const,
            queryKey,
            path,
            expenseId: targetId,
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
        // Same key as the announcements route, which it opens the same way.
        const queryKey = qk.announcement(scope, targetId);
        const path = `/api/fanfare/${scopeSlug}/announcements/${targetId}`;
        await startDetail(queryKey, path, {
            wait: navigating.type === 'popstate',
        });
        return {
            kind: 'announcement' as const,
            queryKey,
            path,
            announcementId: targetId,
        };
    }

    if (targetType === 'invitation') {
        // The invitation is one of the account's bands, by its slug: one it
        // is invited into, or one whose board invites it. This
        // runs alongside the layout's sign-in check: on a reload, the bands
        // are not loaded yet, so it waits for them (at once when they are).
        // Answered or withdrawn, the invitation leads back to the feed.
        const invited = () =>
            get(userFanfares).some(
                (f) =>
                    f.slug === targetId &&
                    (f.is_pending || !!f.board_invitation),
            );
        await auth.check();
        // A notification can tell of an invitation newer than the bands the
        // app holds, so ask the server before giving up.
        if (!invited()) await auth.check(true);
        if (!invited()) throw redirect(302, back);
        return { kind: 'invitation' as const, slug: targetId, back };
    }

    throw redirect(302, back);
}
