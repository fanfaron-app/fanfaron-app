import { derived, get, writable } from 'svelte/store';
import {
    type ApiFetchOptions,
    apiFetch,
    setBandReadOnlyHandler,
    setUnauthorizedHandler,
} from '#lib/api.ts';
import type { FeatureFlags } from '#lib/features.ts';
import { signInHref } from '#lib/invitation.ts';
import { resetLocaleSync, syncLocale } from '#lib/locale-sync.ts';
import { homeHref } from '#lib/nav.ts';
import { clearCache } from '#lib/offline/cache.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import {
    sessionCheckEnded,
    sessionCheckStarted,
    setCacheIdentity,
} from '#lib/offline/identity.ts';
import {
    clearProfile,
    loadProfile,
    saveProfile,
} from '#lib/offline/profile.ts';
import { forgetPush, unsubscribePush } from '#lib/push.ts';
import { queryClient } from '#lib/query.ts';
import {
    forgetReturnPath,
    noteSignedIn,
    rememberSessionEnd,
} from '#lib/return-path.ts';
import { clearSessionId } from '#lib/session-id.ts';
import { resetTimeZoneSync, syncTimeZone } from '#lib/timezone-sync.ts';
import { goto } from '$app/navigation';
import { navigating } from '$app/state';

export interface User {
    id: string;
    name: string;
    email: string | null;
    phone: string | null;
    avatar: string | null;
    calendar_url: string;
    /** The same feed with the confirmed events only. Absent from a profile
     *  cached before the API sent it. */
    calendar_confirmed_url?: string;
    garment_cut: string | null;
    garment_size: string | null;
    diet: string | null;
    /** The language the app is read in, or null until the app saved it. */
    locale: string | null;
    /** The time zone the app is read in, or null until the app saved it.
     *  Absent from a profile cached before the API sent it. */
    timezone?: string | null;
    /** Whether this account may found a band. */
    can_create_bands: boolean;
    /** The band that keeps the account from founding another one: a band on
     *  whose board it sits, in its free months or read-only. Absent from
     *  profiles cached by an older build. */
    band_creation_blocked_by?: { name: string; slug: string } | null;
}

/** What a band's members may do with it right now. */
export interface Cover {
    /** `free` in its free months, `covered` with cover or before billing is
     *  launched, `read_only` when nobody may change it. */
    state: 'free' | 'covered' | 'read_only';
    /** When the free months and the cover run out, or null when they have no
     *  end and for a read-only band. */
    until: string | null;
}

export interface Fanfare extends FeatureFlags {
    id: string;
    name: string;
    slug: string;
    tagline: string | null;
    logo: string | null;
    musician_id: string;
    role: 'MEMBER' | 'BOARD' | 'GUEST';
    is_board: boolean;
    is_pending: boolean;
    primary_instrument_id: string | null;
    /** When the band was created. Absent from profiles cached by an older
     *  build. */
    created_at?: string;
    /** Absent from profiles cached by an older build. */
    cover?: Cover;
    /** The account's demo band, full of made-up content. Absent from profiles
     *  cached by an older build. */
    is_demo?: boolean;
    /** The second band of the account's demo band, which goes with it.
     *  Absent from profiles cached by an older build. */
    is_second_demo?: boolean;
    /** Until when the board sees the getting started card; null when the
     *  band shows none. Absent from profiles cached by an older build. */
    getting_started_until?: string | null;
    /** While pending: who sent the invitation, null when the team did or the
     *  account is gone. Absent from an older server. */
    invited_by_name?: string | null;
    /** While pending: when the invitation lapses. Absent from an older
     *  server. */
    invitation_expires_at?: string | null;
    /** While pending for a board seat: the band has nobody on its board, so
     *  the seat cannot be turned down for a member's place. */
    board_seat_needed?: boolean;
    /** For a member: the board's invitation they have not answered yet.
     *  Absent from an older server. */
    board_invitation?: BoardInvitation | null;
}

/** An invitation onto the board that a member has not answered yet. */
export interface BoardInvitation {
    id: string;
    invited_at: string;
    /** Null when the account is gone or nameless. */
    invited_by_name: string | null;
    expires_at: string;
}

interface AuthState {
    user: User | null;
    fanfares: Fanfare[];
    loading: boolean;
    checked: boolean;
    checkedAt: number | null;
}

const CACHE_TTL_MS = 24 * 60 * 60 * 1000; // 1 day

const initialState: AuthState = {
    user: null,
    fanfares: [],
    loading: false,
    checked: false,
    checkedAt: null,
};

function createAuthStore() {
    const { subscribe, set, update } = writable<AuthState>(initialState);

    /** Whether the session was dropped, by a 401 or a logout, since the last
     *  sign-in. Not set when the app starts offline with no profile: the
     *  session it still holds is cleared by the first 401. */
    let signedOut = false;

    const authed = (user: User, fanfares: Fanfare[]) => {
        signedOut = false;
        noteSignedIn(user.id);
        set({
            user,
            fanfares,
            loading: false,
            checked: true,
            checkedAt: Date.now(),
        });
    };

    const unauthed = () =>
        set({
            user: null,
            fanfares: [],
            loading: false,
            checked: true,
            checkedAt: Date.now(),
        });

    /** Stay authenticated from the persisted profile (offline / server error). */
    async function restoreFromCache(): Promise<boolean> {
        const profile = await loadProfile();
        if (!profile?.user) {
            // No user known: the responses that wait for this check are dropped.
            sessionCheckEnded();
            unauthed();
            return false;
        }
        setCacheIdentity(profile.user.id);
        authed(profile.user, profile.fanfares ?? []);
        return true;
    }

    /** The server signed in another user than the one shown: the session of
     *  the previous one ended, as a logout would end it. What belonged to it
     *  goes, before the new user is shown. The session itself stays: it is
     *  the new user's. */
    function endPreviousUser(): void {
        forgetReturnPath();
        resetLocaleSync();
        resetTimeZoneSync();
        void forgetPush();
        clearCache();
        queryClient.clear();
    }

    /** The requests to /api/auth/me sent so far, and the one whose answer the
     *  store shows. An answer older than the one shown is dropped: a check
     *  forced after a write must not be undone by a request sent before it. */
    let sent = 0;
    let shown = 0;

    /** Whether the server answered since the start, or could not be reached,
     *  and the last request sent to it. */
    let answered = false;
    let latest: Promise<boolean> | null = null;

    /** Ask the server who is signed in, and show its answer. */
    function ask(options: ApiFetchOptions): Promise<boolean> {
        const run = askServer(options);
        latest = run;
        const done = () => {
            answered = true;
        };
        run.then(done, done);
        return run;
    }

    /** The request behind ask. */
    async function askServer(options: ApiFetchOptions): Promise<boolean> {
        const request = ++sent;
        update((s) => ({ ...s, loading: true }));
        sessionCheckStarted();
        const current = () => get({ subscribe }).user !== null;

        try {
            const response = await apiFetch('/api/auth/me', undefined, options);
            if (request < shown) return current();
            shown = request;

            if (response.ok) {
                const data = await response.json();
                const previous = get({ subscribe }).user;
                const other = previous !== null && previous.id !== data.user.id;
                if (other) endPreviousUser();
                setCacheIdentity(data.user.id);
                void saveProfile(data.user, data.fanfares);
                authed(data.user, data.fanfares);
                syncLocale(data.user.locale);
                syncTimeZone(data.user.timezone);
                if (other) {
                    goto(
                        homeHref(
                            (data.fanfares as Fanfare[]).filter(
                                (f) => !f.is_pending,
                            ),
                        ),
                    );
                }
                return true;
            }

            if (response.status === 401) {
                // apiFetch already triggered handleUnauthorized (logout).
                unauthed();
                return false;
            }

            // Server error (5xx): keep the session, fall back to the cache.
            return await restoreFromCache();
        } catch {
            if (request < shown) return current();
            shown = request;
            // Network failure: stay authenticated from the cached profile.
            return await restoreFromCache();
        }
    }

    /** The first check of a start. With a profile on the device, the app opens
     *  at once as that user, and the server confirms it in the background.
     *  Without one, the check waits for the server. */
    async function start(options: ApiFetchOptions): Promise<boolean> {
        const profile = await loadProfile();
        // A forced check may have answered while the profile was read.
        const state = get({ subscribe });
        if (state.checked) return state.user !== null;
        if (!profile?.user) return ask(options);
        setCacheIdentity(profile.user.id);
        authed(profile.user, profile.fanfares ?? []);
        // Without the caller's options: the page shown was opened on the
        // profile, so a 401 always leaves it for the sign-in.
        void ask({});
        return true;
    }

    /** The check in progress, which a check that does not force joins. */
    let checking: Promise<boolean> | null = null;

    const store = {
        subscribe,

        /** Resolve the current user. Uses the in-memory state, then the profile
         *  kept on the device while the server confirms it, then the network.
         *  Only a real 401 logs the user out. `force` waits for the server. */
        check(force = false, options: ApiFetchOptions = {}): Promise<boolean> {
            const state = get({ subscribe });

            const cacheExpired =
                state.checkedAt !== null &&
                Date.now() - state.checkedAt > CACHE_TTL_MS;

            if (state.checked && !force && !cacheExpired) {
                return Promise.resolve(state.user !== null);
            }
            if (checking && !force) return checking;

            const run = state.checked || force ? ask(options) : start(options);
            checking = run;
            const done = () => {
                if (checking === run) checking = null;
            };
            run.then(done, done);
            return run;
        },

        /** Resolve once the server has said who is signed in, or could not
         *  be reached. A form that copies the user once waits for it: the
         *  profile kept on the device may be out of date. Joins the request
         *  in flight rather than sending another. */
        async confirmed(): Promise<void> {
            await store.check();
            if (!answered) await latest;
        },

        /** Log out: wipe token, profile and all cached data. */
        clear() {
            signedOut = true;
            forgetReturnPath();
            clearSessionId();
            resetLocaleSync();
            resetTimeZoneSync();
            void forgetPush();
            void clearProfile();
            clearCache();
            setCacheIdentity(null);
            queryClient.clear();
            unauthed();
        },

        /** Log out on purpose: tell the server, then wipe and go back to the
         *  login screen. The 401 handler below is the same ending for a session
         *  that was already gone.
         *
         *  Refused when the server is out of reach, rather than done by halves.
         *  The web build's credential is an HttpOnly cookie that only the server
         *  can drop: wiping localStorage, the caches and both IndexedDB
         *  databases still leaves /api/auth/me answering 200, so a local-only
         *  logout would show the login screen and then sign the musician back in
         *  on the next check — a promise broken silently, on the device they
         *  just handed over. The catch is the same answer for a link that
         *  dropped without the store hearing about it yet; apiFetch reports the
         *  server unreachable before it rethrows, so by then the notice is
         *  accurate. */
        async logout() {
            if (blockedOffline()) return;
            await unsubscribePush();
            try {
                await apiFetch('/api/auth/logout', { method: 'POST' });
            } catch {
                blockedOffline();
                return;
            }
            store.clear();
            goto(signInHref());
        },

        /** Handle 401: clear everything and redirect to login. The page is kept
         *  so that the login leads back to it.
         *
         *  Only the first 401 since the sign-in does this. Clearing the query cache makes the
         *  queries still on screen fetch again, and each gets a 401 of its
         *  own. Handling those again would clear the cache once more, and
         *  their navigation would override the one of the login form. */
        handleUnauthorized(leave = true) {
            if (signedOut) return;
            signedOut = true;
            // During a navigation, the page the user was going to.
            rememberSessionEnd(
                leave
                    ? (navigating.to?.url ?? new URL(window.location.href))
                    : null,
                get(store).user?.id,
            );
            clearSessionId();
            resetLocaleSync();
            resetTimeZoneSync();
            void forgetPush();
            void clearProfile();
            setCacheIdentity(null);
            clearCache();
            queryClient.clear();
            unauthed();
            if (leave) goto(signInHref());
        },

        /** Reset to initial state (forces re-check on next navigation). */
        reset() {
            set(initialState);
        },
    };

    // Register 401 handler
    setUnauthorizedHandler((leave) => store.handleUnauthorized(leave));
    setBandReadOnlyHandler(() => {
        store.check(true);
    });

    return store;
}

export const auth = createAuthStore();

export const isAuthenticated = derived(auth, ($auth) => $auth.user !== null);
export const isLoading = derived(auth, ($auth) => $auth.loading);
export const currentUser = derived(auth, ($auth) => $auth.user);
export const userFanfares = derived(auth, ($auth) => $auth.fanfares);
