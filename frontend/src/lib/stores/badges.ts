import { writable } from 'svelte/store';
import { apiFetch } from '#lib/api.ts';

interface BadgeCounts {
    unansweredEvents: number;
    unreadAnnouncements: number;
    pendingExpenses: number;
}

const { subscribe, set } = writable<Record<string, BadgeCounts>>({});

/** Fetch badge counts from the API and update the store. */
async function refresh(): Promise<void> {
    try {
        const response = await apiFetch('/api/auth/badge-counts');
        if (!response.ok) return;

        const data: Record<
            string,
            {
                unanswered_events: number;
                unread_announcements: number;
                pending_expenses: number;
            }
        > = await response.json();

        const mapped: Record<string, BadgeCounts> = {};
        for (const [slug, counts] of Object.entries(data)) {
            mapped[slug] = {
                unansweredEvents: counts.unanswered_events,
                unreadAnnouncements: counts.unread_announcements,
                pendingExpenses: counts.pending_expenses,
            };
        }
        set(mapped);
    } catch {
        // Silently fail — badges are non-critical
    }
}

/** Mark all announcements as read for a fanfare, then refresh counts. */
async function markAnnouncementsRead(slug: string): Promise<void> {
    try {
        await apiFetch(`/api/fanfare/${slug}/announcements/mark-read`, {
            method: 'POST',
        });
        await refresh();
    } catch {
        // Silently fail
    }
}

export const badges = { subscribe, refresh, markAnnouncementsRead };
