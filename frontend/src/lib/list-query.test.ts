import { type InfiniteData, onlineManager } from '@tanstack/svelte-query';
import { afterEach, expect, it } from 'vitest';
import { findListItem, narrowedRows } from './list-query';
import { queryClient } from './query';

type Page = { items: number[] };

afterEach(() => {
    onlineManager.setOnline(true);
});

/** Rows kept for the same list only, with the odd numbers left out. */
const placeholder = narrowedRows<Page, null>(
    (key) => key[1] === 'band',
    (page) => ({ items: page.items.filter((n) => n % 2 === 0) }),
    (page) => page.items.length,
);

const previous: InfiniteData<Page, null> = {
    pages: [{ items: [1, 2, 3] }, { items: [4, 5] }],
    pageParams: [null, null],
};

it('keeps the rows shown, minus those the new filters leave out', () => {
    expect(placeholder(previous, { queryKey: ['events', 'band'] })).toEqual({
        pages: [{ items: [2] }, { items: [4] }],
        pageParams: [null, null],
    });
});

it('keeps nothing from another list', () => {
    expect(placeholder(previous, { queryKey: ['events', 'other'] })).toBe(
        undefined,
    );
});

it('keeps nothing before a first load', () => {
    expect(placeholder(undefined, undefined)).toBe(undefined);
});

it('keeps nothing when no row is left', () => {
    const odd = { pages: [{ items: [1, 3] }], pageParams: [null] };
    expect(placeholder(odd, { queryKey: ['events', 'band'] })).toBe(undefined);
});

it('keeps nothing offline, where the new rows cannot load', () => {
    onlineManager.setOnline(false);
    expect(placeholder(previous, { queryKey: ['events', 'band'] })).toBe(
        undefined,
    );
});

it('finds an item of a cached list by its id', () => {
    queryClient.setQueryData(['events', 'band', 'upcoming'], {
        pages: [
            { items: [{ id: 'a' }], next: 'x' },
            { items: [{ id: 'b', name: 'Parade' }], next: null },
        ],
        pageParams: [null, 'x'],
    });
    expect(findListItem(['events'], 'b')).toEqual({ id: 'b', name: 'Parade' });
    expect(findListItem(['events'], 'c')).toBe(undefined);
    expect(findListItem(['pieces'], 'b')).toBe(undefined);
});

it('prefers a paged list to a plain array', () => {
    // The "is this section empty" probe shares the prefix.
    queryClient.clear();
    queryClient.setQueryData(['events', 'probe'], [{ id: 'b' }]);
    queryClient.setQueryData(['events', 'none'], null);
    queryClient.setQueryData(['events', 'band'], {
        pages: [{ items: [{ id: 'b', name: 'Parade' }], next: null }],
        pageParams: [null],
    });
    expect(findListItem(['events'], 'b')).toEqual({ id: 'b', name: 'Parade' });
});

it('finds an item of a cached plain array', () => {
    queryClient.clear();
    queryClient.setQueryData(
        ['setlists', 'band'],
        [{ id: 'a', name: 'Summer' }, null, { id: 'b', name: 'Parade' }],
    );
    expect(findListItem(['setlists'], 'b')).toEqual({
        id: 'b',
        name: 'Parade',
    });
    expect(findListItem(['setlists'], 'c')).toBe(undefined);
});
