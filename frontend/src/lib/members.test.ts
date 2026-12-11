import { describe, expect, it } from 'vitest';
import { memberNeighbors } from './members';

/** A musician of the members list. */
function mu(id: string, state: 'pending' | 'member' | 'left' = 'member') {
    return { id, is_pending: state === 'pending', has_left: state === 'left' };
}

// In the order the API sends them, which is not the order shown.
const list = [mu('ann'), mu('old', 'left'), mu('bob'), mu('new', 'pending')];

describe('memberNeighbors', () => {
    it('follows the list the board sees, from one group to the next', () => {
        // Pending invitations, then members, then members who left.
        expect(memberNeighbors(list, true, 'new')).toEqual({
            previous: null,
            next: mu('ann'),
        });
        expect(memberNeighbors(list, true, 'bob')).toEqual({
            previous: mu('ann'),
            next: mu('old', 'left'),
        });
        expect(memberNeighbors(list, true, 'old')).toEqual({
            previous: mu('bob'),
            next: null,
        });
    });

    it('stays among the members for a musician', () => {
        expect(memberNeighbors(list, false, 'ann')).toEqual({
            previous: null,
            next: mu('bob'),
        });
        expect(memberNeighbors(list, false, 'bob')).toEqual({
            previous: mu('ann'),
            next: null,
        });
    });

    it('has no neighbours for a musician the list does not show', () => {
        expect(memberNeighbors(list, false, 'new')).toEqual({
            previous: null,
            next: null,
        });
    });
});
