import * as m from '#lib/paraglide/messages.js';

export type PlayabilityStatus = 'playable' | 'uncertain' | 'not_playable';

/** What each playability status is called, wherever a section shows one. */
export const PLAYABILITY_LABELS: Record<PlayabilityStatus, () => string> = {
    playable: m.eventDetail_playable,
    uncertain: m.eventDetail_uncertain,
    not_playable: m.eventDetail_notPlayable,
};

/** The tonal fill a section's count takes for each status. */
export const PLAYABILITY_TONES: Record<PlayabilityStatus, string> = {
    playable: 'preset-tonal-success',
    uncertain: 'preset-tonal-warning',
    not_playable: 'preset-tonal-error',
};
