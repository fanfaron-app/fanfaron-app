/**
 * One order for the items of several ordered lists, keeping the order of
 * each. The lists must agree where they share items, as the pages of one
 * sorted list do. An item new to the result goes before the next item of its
 * own list that the result already holds, else after the one before it.
 */
export function mergeOrders(lists: string[][]): string[] {
    const merged: string[] = [];
    for (const list of lists) {
        let after = -1;
        list.forEach((item, index) => {
            const at = merged.indexOf(item);
            if (at >= 0) {
                after = at;
                return;
            }
            const next = list
                .slice(index + 1)
                .map((later) => merged.indexOf(later))
                .find((place) => place >= 0);
            const place = next ?? after + 1;
            merged.splice(place, 0, item);
            after = place;
        });
    }
    return merged;
}
