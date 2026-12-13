import { neighborsIn } from '#lib/list-neighbors.svelte.ts';
import * as m from '#lib/paraglide/messages.js';
import { formatIdentifier } from '#lib/phone.ts';

/** The name the members screens show. An invitation shows the identifier it
 *  went to, a phone number written the local way rather than as stored. */
export function memberName(mu: {
    user_name: string;
    is_pending: boolean;
    is_expired?: boolean;
}): string {
    if (!mu.user_name) return m.musicians_newUser();
    return mu.is_pending || mu.is_expired
        ? formatIdentifier(mu.user_name)
        : mu.user_name;
}

/** Localized label for a musician role enum. */
export function roleLabel(role: string): string {
    const labels: Record<string, string> = {
        MEMBER: m.musicians_roleMember(),
        BOARD: m.fanfare_board(),
        GUEST: m.musicians_roleGuest(),
    };
    return labels[role] ?? role;
}

/** The groups of the members list, in the order it shows them. The board
 *  also sees the pending invitations, first, and the members who left, last. */
export function memberGroups<
    T extends { is_pending: boolean; has_left: boolean },
>(list: T[], isBoard: boolean): { pending: T[]; onRoster: T[]; left: T[] } {
    return {
        pending: isBoard ? list.filter((mu) => mu.is_pending) : [],
        // Guests are listed with the other members, with a badge: in a group
        // of their own at the end, nobody found them.
        onRoster: list.filter((mu) => !mu.is_pending && !mu.has_left),
        left: isBoard ? list.filter((mu) => mu.has_left) : [],
    };
}

/** The musicians before and after `id` in the members list, as it shows
 *  them: a swipe goes on from one group to the next. */
export function memberNeighbors<
    T extends { id: string; is_pending: boolean; has_left: boolean },
>(
    list: T[],
    isBoard: boolean,
    id: string,
): { previous: T | null; next: T | null } {
    const { pending, onRoster, left } = memberGroups(list, isBoard);
    const { previous, next } = neighborsIn(
        [...pending, ...onRoster, ...left],
        id,
    );
    return { previous, next };
}

/** What a band's settings say of the musician's place in the band. */
export function placeInBand(musician: {
    is_board: boolean;
    role: string;
}): string {
    if (musician.is_board) return m.settings_youAreBoard();
    if (musician.role === 'GUEST') return m.settings_youAreGuest();
    return m.settings_youAreMember();
}
