/**
 * Duplicating a setlist: the copy gets the same tunes in the same order, none
 * of the events, and opens on its edit page so it can be renamed.
 */
import { MutationObserver } from '@tanstack/svelte-query';
import { writeErrorMessage } from '#lib/errors.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { setlistHref } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { queryClient } from '#lib/query.ts';
import { toaster } from '#lib/toast.ts';
import { goto } from '$app/navigation';

/** The longest name the server stores for a setlist. */
const NAME_MAX = 200;

/** The copy's name, cut short so that "(copy)" still fits. */
export function copyName(name: string): string {
    const full = m.setlists_copyName({ name });
    if (full.length <= NAME_MAX) return full;
    const room = name.length - (full.length - NAME_MAX) - 1;
    // Cut by character, not by UTF-16 unit: an emoji cut in half is not text
    // the server can store.
    const kept = Array.from(name.slice(0, room + 1))
        .slice(0, -1)
        .join('');
    return m.setlists_copyName({ name: `${kept}…` });
}

interface Duplicate {
    slug: string;
    setlistId: string;
    name: string;
}

// The copy shows in the setlists list.
const duplicate = new MutationObserver(queryClient, {
    mutationFn: ({ slug, setlistId, name }: Duplicate) =>
        writeJson<{ id: string }>(
            'POST',
            `/api/fanfare/${slug}/setlists/${setlistId}/duplicate`,
            { name: copyName(name) },
        ),
    meta: { invalidates: [['setlists'], ['setlist']] },
});

/** A copy is being made or opened: a second tap must not make another. */
let busy = false;

/** Copy a setlist, then open the copy's edit page. */
export async function duplicateSetlist(opts: {
    isAll: boolean;
    slug: string;
    setlistId: string;
    name: string;
}): Promise<void> {
    // Offline, the header action that calls this is already turned off.
    if (busy) return;
    busy = true;
    try {
        const copy = await duplicate.mutate(opts);
        toaster.success({ description: m.setlists_duplicated() });
        await goto(
            setlistHref({
                isAll: opts.isAll,
                slug: opts.slug,
                setlistId: copy.id,
                edit: true,
            }),
        );
    } catch (err) {
        toaster.error({
            description: writeErrorMessage(err, m.setlists_failedToDuplicate),
        });
    } finally {
        busy = false;
    }
}
