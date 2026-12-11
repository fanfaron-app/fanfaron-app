import { mutationOptions } from '@tanstack/svelte-query';
import type { FeatureFlags } from '#lib/features.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { qk } from '#lib/query.ts';

/** What the board changes on the band itself. */
export interface BandSettings extends Partial<FeatureFlags> {
    name?: string;
    tagline?: string | null;
}

/** The band as the settings endpoint returns it. */
export interface BandSettingsResponse extends FeatureFlags {
    name: string;
    tagline: string | null;
}

/** The board changes the band's name, tagline or sections. This refreshes
 *  the band context. The screen refreshes the account's bands. `scope` sends
 *  the changes one at a time, so an older one never lands last. */
export function updateBandOptions(slug: string) {
    return mutationOptions({
        scope: { id: `band-settings-${slug}` },
        mutationFn: (settings: BandSettings) =>
            writeJson<BandSettingsResponse>(
                'PATCH',
                `/api/fanfare/${slug}/settings`,
                settings,
            ),
        meta: { invalidates: [qk.fanfare(slug)] },
    });
}
