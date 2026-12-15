import { mutationOptions } from '@tanstack/svelte-query';
import { writeErrorMessage } from '#lib/errors.ts';
import { writeJson } from '#lib/mutations/write.ts';
import * as m from '#lib/paraglide/messages.js';
import type { GettingStarted } from '#lib/queries/getting-started.ts';
import { qk, queryClient } from '#lib/query.ts';
import { toaster } from '#lib/toast.ts';

/** The key of the writes that close a band's getting started card. Their
 *  variables are the band's slug. */
export const CLOSE_GETTING_STARTED = ['getting-started-close'];

/**
 * A board member closes the getting started card of a band. The feed hides
 * the card while the write is on its way (it reads the pending writes), so a
 * read that lands meanwhile cannot bring it back. Once the server has it, the
 * cache says the card is closed. If the server refuses, the card comes back
 * and a toast says so.
 */
export function closeGettingStartedOptions() {
    return mutationOptions({
        mutationKey: CLOSE_GETTING_STARTED,
        mutationFn: (slug: string) =>
            writeJson('POST', `/api/fanfare/${slug}/getting-started/close`),
        onSuccess: async (_data, slug) => {
            const queryKey = qk.gettingStarted(slug);
            // A read sent before the write would answer that it is open.
            await queryClient.cancelQueries({ queryKey });
            queryClient.setQueryData<GettingStarted | null>(
                queryKey,
                (old) => old && { ...old, closed: true },
            );
        },
        onError: (err) => {
            toaster.error({
                description: writeErrorMessage(err, m.common_connectionError),
            });
        },
    });
}
