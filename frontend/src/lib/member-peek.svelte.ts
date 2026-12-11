/** Who the member card shows. One card serves the whole band layout. */

/** What the tapped place already knows about the person. The card adds the
 *  rest (instrument, role) from the band's member list, and reads there too
 *  whatever is left out here. */
export interface PeekPerson {
    musicianId: string;
    name: string;
    avatar?: string | null;
    /** Only what this reader may see: the API already filtered it. */
    email?: string | null;
    phone?: string | null;
    /** No longer in the band, which is why no contact detail comes with it. */
    hasLeft?: boolean;
}

export const memberPeek = $state<{
    open: boolean;
    slug: string;
    person: PeekPerson | null;
}>({ open: false, slug: '', person: null });

/** Show the card of a member of the band at `slug`. */
export function openMemberPeek(slug: string, person: PeekPerson): void {
    memberPeek.slug = slug;
    memberPeek.person = person;
    memberPeek.open = true;
}
