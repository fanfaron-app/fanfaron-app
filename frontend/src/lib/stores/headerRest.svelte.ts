// A page that opens scrolled on purpose, as the agenda opens on today, keeps
// the top app bar flat while it stands where it opened. Otherwise the bar
// would show content under it from the first frame, unlike every other page.
// The app is a client-only SPA, so this module-level $state is one instance.

const rest = $state<{ at: (() => boolean) | null }>({ at: null });

/** Keep the bar flat while `at` holds. Returns the function that stops it. */
export function setHeaderRest(at: () => boolean): () => void {
    rest.at = at;
    return () => {
        if (rest.at === at) rest.at = null;
    };
}

/** Whether the page stands where it opened, so the bar stays flat. */
export function headerAtRest(): boolean {
    return rest.at?.() ?? false;
}
