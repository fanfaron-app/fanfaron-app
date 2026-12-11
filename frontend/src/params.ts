import { defineParams } from '@sveltejs/kit/params';

export const params = defineParams({
    /** The letter of a short link: e for an event, p for a piece, s for a
     *  setlist, a for an announcement. */
    share: (param) =>
        param === 'e' || param === 'p' || param === 's' || param === 'a'
            ? param
            : undefined,
});
