import { describe, expect, it } from 'vitest';
import { mergeOrders } from '#lib/merge-order.ts';

describe('mergeOrders', () => {
    it('keeps the order of a single list', () => {
        expect(mergeOrders([['a', 'b', 'c']])).toEqual(['a', 'b', 'c']);
    });

    it('puts an item of a later list between the items it falls between', () => {
        // A guest saxophone comes in with older events, between the trumpets
        // and the trombones.
        expect(
            mergeOrders([
                ['trumpet', 'trombone'],
                ['trumpet', 'sax', 'trombone'],
            ]),
        ).toEqual(['trumpet', 'sax', 'trombone']);
    });

    it('puts a new item before the next one its list shares', () => {
        expect(
            mergeOrders([
                ['b', 'c'],
                ['a', 'c'],
            ]),
        ).toEqual(['b', 'a', 'c']);
    });

    it('adds the items after the last one shared', () => {
        expect(mergeOrders([['a'], ['a', 'b', 'c']])).toEqual(['a', 'b', 'c']);
    });
});
