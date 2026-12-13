import { queryOptions } from '@tanstack/svelte-query';
import { apiQuery, qk } from '#lib/query.ts';
import type { BoardInvitation } from '#lib/stores/auth.ts';

export interface InstrumentInfo {
    id: string;
    kind: string;
}

export interface MusicianItem {
    id: string;
    user_name: string;
    email: string | null;
    phone: string | null;
    avatar: string | null;
    // Null both where nothing was entered and where this reader may not see
    // it — the board, and the member themselves, are the only ones served.
    garment_cut: string | null;
    garment_size: string | null;
    diet: string | null;
    primary_instrument: InstrumentInfo | null;
    role: string;
    is_board: boolean;
    is_pending: boolean;
    has_left: boolean;
    created_at: string;
    /** For an invitation, when it lapses, or lapsed. Absent from an older
     *  server. */
    invitation_expires_at?: string | null;
    /** An invitation nobody answered in time. Absent from an older server. */
    is_expired?: boolean;
    /** For an invitation, who sent it; null when the team did or the account
     *  is gone. Absent from an older server. */
    invited_by_name?: string | null;
    /** For a member, the board's invitation not answered yet. Served to the
     *  board only. Absent from an older server. */
    board_invitation?: BoardInvitation | null;
}

/** The roster of a band. */
export function musiciansOptions(slug: string) {
    return queryOptions({
        queryKey: qk.musicians(slug),
        queryFn: () =>
            apiQuery<MusicianItem[]>(`/api/fanfare/${slug}/musicians`),
    });
}

/** The band's invitations that lapsed lately, for its board. Asked apart from
 *  the roster: the other screens would read them as members. */
export function expiredInvitationsOptions(slug: string) {
    return queryOptions({
        queryKey: [...qk.musicians(slug), 'expired'] as const,
        queryFn: () =>
            apiQuery<MusicianItem[]>(
                `/api/fanfare/${slug}/musicians?expired=true`,
            ),
    });
}
