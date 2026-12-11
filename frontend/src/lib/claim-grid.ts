// The columns shared by every table of claims on a page, so that the amounts
// of one table line up with those of the next. The page holds the grid; each
// card is a subgrid of it, and each row a subgrid of its card.
//
// Narrow: the title on its own line, then spent → reimbursed. The spent amount
// then takes the first column, aligned right, which keeps a phone's row as
// short as it can be. Wide: the title beside spent and reimbursed. A row that
// is a link shows it by its hover, with no chevron.

/** The page's grid, inside an `@container` that decides narrow or wide. */
export const CLAIM_GRID =
    'grid grid-cols-[minmax(0,1fr)_1rem_max-content] gap-x-2 @min-[35rem]:grid-cols-[minmax(0,1fr)_max-content_max-content] @min-[35rem]:gap-x-4';

/** A card of claims, across the whole grid. */
export const CLAIM_CARD =
    'card preset-outlined-surface-200-800 p-3 col-span-full grid grid-cols-subgrid content-start';

/** A row of a card. */
export const CLAIM_ROW = 'col-span-full grid grid-cols-subgrid items-center';

/** The name of a section of claims, across the whole grid. */
export const CLAIM_SECTION =
    'col-span-full text-xs font-semibold uppercase tracking-wide text-surface-400';

/** The title cell: its own line when narrow, the first column when wide. */
export const CLAIM_TITLE = 'col-span-full min-w-0 @min-[35rem]:col-span-1';

/** The spent cell: the first column when narrow, the second when wide. */
export const CLAIM_SPENT =
    'col-start-1 justify-self-end text-sm text-surface-600-400 tabular-nums whitespace-nowrap @min-[35rem]:col-start-2';

/** The arrow from spent to reimbursed, when narrow only. */
export const CLAIM_ARROW =
    'justify-self-center text-surface-400 @min-[35rem]:hidden';

/** The total under a column of fields. Its right padding matches the field's
 *  padding, gap and chevron, so the total sits under the fields' amounts. */
export const CLAIM_PLAIN = 'justify-self-end pr-9';
