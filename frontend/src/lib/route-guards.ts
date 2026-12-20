import { redirect } from '@sveltejs/kit';
import { type FeatureFlags, featureAvailable } from '#lib/features.ts';

// Called from a load, so the page never shows to someone sent away, and the
// back gesture does not lead to it again.

/** Send to `away` a musician who is not on the band's board. */
export function requireBoard(
    musician: { is_board: boolean } | null | undefined,
    away: string,
): void {
    if (!musician?.is_board) redirect(302, away);
}

/** Send to `away` when the band turned `feature` off. */
export function requireFeature(
    fanfare: FeatureFlags | null | undefined,
    feature: string,
    away: string,
): void {
    if (!fanfare || !featureAvailable(fanfare, feature)) redirect(302, away);
}
