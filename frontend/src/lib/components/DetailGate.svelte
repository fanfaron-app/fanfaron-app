<script lang="ts" generics="T">
// What a detail page shows while its load does not wait for the data
// (startDetail): the page as soon as the data is there, a skeleton shaped like
// it until then, and a failure where there is nothing to show. The page opens
// at the tap; per Material 3, a skeleton keeps the layout stable while it
// loads.
//
// An item that is gone or out of reach (404, 403) keeps the skeleton:
// leaveWhenGone takes the reader back to the list. A swipe preview shows no
// failure: it is not the page being read.
import type { Snippet } from 'svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import { ApiError } from '#lib/query.ts';

interface Props {
    /** The detail query, as createDetailQuery returns it. */
    query: {
        readonly data: T | undefined;
        readonly error: unknown;
        readonly isFetching: boolean;
        refetch: () => unknown;
    };
    /** A swipe preview, beside the page being read. */
    preview?: boolean;
    /** The page, once the data is there. */
    content: Snippet<[T]>;
    /** The page while the data loads: what is known, and skeletons. */
    skeleton: Snippet;
}

const { query, preview = false, content, skeleton }: Props = $props();

// query.data wakes its readers on every change of state, such as a refetch
// that starts. A $derived wakes them only when the data changes.
const data = $derived(query.data);

const failure = $derived.by(() => {
    const err = query.error;
    if (data !== undefined || preview || query.isFetching || !err) return null;
    if (err instanceof ApiError) {
        if (err.status === 403 || err.status === 404) return null;
        return { status: err.status };
    }
    return { status: undefined };
});
</script>

{#if data !== undefined}
	{@render content(data)}
{:else if failure}
	<LoadFailure retry={() => query.refetch()} status={failure.status} />
{:else}
	{@render skeleton()}
{/if}
