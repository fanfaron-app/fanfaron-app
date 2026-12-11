// The page someone asked for while logged out, kept for the length of the tab
// so the login leads back to it rather than to the home page.

const RETURN_PATH_KEY = 'return_path';

/** The id of the user whose session ended on the page kept. */
const RETURN_USER_KEY = 'return_path_user';

/** The id of the last user who signed in, in this tab, until the session ends. */
const SIGNED_IN_KEY = 'signed_in_user';

/** Read a key. A browser that blocks storage gives nothing. */
function read(key: string): string | null {
    try {
        return sessionStorage.getItem(key);
    } catch {
        return null;
    }
}

/** Write a key, or remove it when the value is null. A browser that blocks
 *  storage keeps nothing. */
function write(key: string, value: string | null): void {
    try {
        if (value === null) {
            sessionStorage.removeItem(key);
        } else {
            sessionStorage.setItem(key, value);
        }
    } catch {
        // Storage blocked: the login leads to the home page.
    }
}

/** Whether a path stays on this site: it starts with one slash, and not with
 *  two or a backslash, which a browser reads as another host. */
function isOnSite(path: string): boolean {
    return /^\/(?![/\\])/.test(path);
}

/** Whether a page is one of the steps of the login, which nobody asks for. */
function isSignIn(pathname: string): boolean {
    return (
        pathname === '/' ||
        pathname === '/verify' ||
        pathname.startsWith('/join/')
    );
}

/** Note the user who just signed in. */
export function noteSignedIn(userId: string): void {
    write(SIGNED_IN_KEY, userId);
}

/** The page a load asks for, with its hash. SvelteKit hides `url.hash` from
 *  load, so the hash comes from the address bar when it already shows that
 *  page, as for a link opened from outside. */
export function withAddressHash(url: URL, address: URL): URL {
    const page = new URL(url.pathname + url.search, address.origin);
    if (address.pathname === url.pathname && address.search === url.search) {
        page.hash = address.hash;
    }
    return page;
}

/** Keep the page asked for, to come back to it after the login. The pages of
 *  the login itself are not kept. With an owner, only that user gets the page
 *  back. Saved again without an owner, the same page keeps its owner. */
export function rememberReturnPath(url: URL, owner?: string | null): void {
    const path = url.pathname + url.search + url.hash;
    if (!isOnSite(path) || isSignIn(url.pathname)) return;
    const keptOwner =
        read(RETURN_PATH_KEY) === path ? read(RETURN_USER_KEY) : null;
    // The owner first: a path saved without its owner would go to anyone.
    write(RETURN_USER_KEY, owner ?? keptOwner);
    write(RETURN_PATH_KEY, path);
}

/** Note the end of a session, and keep its page (if any) for the user of that
 *  session only. After a reload, the user is not in memory yet: the last user
 *  who signed in in this tab is taken instead. A page asked for later is for
 *  anyone. */
export function rememberSessionEnd(url: URL | null, userId?: string): void {
    const owner = userId ?? read(SIGNED_IN_KEY);
    write(SIGNED_IN_KEY, null);
    if (url) rememberReturnPath(url, owner);
}

/** The page kept before the login, once: it is forgotten as it is read. Only
 *  its owner gets it back, if it has one. */
export function takeReturnPath(userId?: string): string | null {
    const path = read(RETURN_PATH_KEY);
    const owner = read(RETURN_USER_KEY);
    write(RETURN_PATH_KEY, null);
    write(RETURN_USER_KEY, null);
    if (owner && owner !== userId) return null;
    return path && isOnSite(path) ? path : null;
}

/** Forget the page kept and the user who signed in, as a logout on purpose
 *  does. */
export function forgetReturnPath(): void {
    write(RETURN_PATH_KEY, null);
    write(RETURN_USER_KEY, null);
    write(SIGNED_IN_KEY, null);
}
