// Per-band feature toggles, mirroring the backend fanfare.feature_available:
// setlists depend on partitions and playability on events; everything else maps
// to its own flag, and unknown features (the always-on activity feed) stay on.

import * as m from '#lib/paraglide/messages.js';

export interface FeatureFlags {
    announcements_enabled: boolean;
    events_enabled: boolean;
    partitions_enabled: boolean;
    setlists_enabled: boolean;
    expenses_enabled: boolean;
    playability_enabled: boolean;
}

/** The toggleable features in display order, with their dependency.
 *  Shared by the settings and band-creation toggle groups. */
export const FEATURE_TOGGLE_FIELDS: {
    key: keyof FeatureFlags;
    dep: keyof FeatureFlags | null;
}[] = [
    { key: 'announcements_enabled', dep: null },
    { key: 'events_enabled', dep: null },
    { key: 'playability_enabled', dep: 'events_enabled' },
    { key: 'partitions_enabled', dep: null },
    { key: 'setlists_enabled', dep: 'partitions_enabled' },
    { key: 'expenses_enabled', dep: null },
];

/** Localized label for a feature toggle. */
export function featureLabel(key: keyof FeatureFlags): string {
    switch (key) {
        case 'announcements_enabled':
            return m.fanfare_navAnnouncements();
        case 'events_enabled':
            return m.fanfare_navEvents();
        case 'playability_enabled':
            return m.settings_featurePlayability();
        case 'partitions_enabled':
            return m.fanfare_navPartitions();
        case 'setlists_enabled':
            return m.setlists_heading();
        case 'expenses_enabled':
            return m.fanfare_navExpenses();
    }
}

/** All features enabled — the opt-out default for a new band. */
export function defaultFeatureFlags(): FeatureFlags {
    return {
        announcements_enabled: true,
        events_enabled: true,
        partitions_enabled: true,
        setlists_enabled: true,
        expenses_enabled: true,
        playability_enabled: true,
    };
}

/** Whether a feature is usable for a band, honoring feature dependencies.
 *  Unknown features (the always-on activity feed) stay available. */
export function featureAvailable(band: FeatureFlags, feature: string): boolean {
    if (feature === 'setlists')
        return band.setlists_enabled && band.partitions_enabled;
    if (feature === 'playability')
        return band.playability_enabled && band.events_enabled;
    if (feature === 'announcements') return band.announcements_enabled;
    if (feature === 'events') return band.events_enabled;
    if (feature === 'partitions') return band.partitions_enabled;
    if (feature === 'expenses') return band.expenses_enabled;
    return true;
}
