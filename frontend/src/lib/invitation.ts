// An invitation link followed while signed out, remembered in the tab so that
// signing in, naming oneself or signing out again all come back to it, until
// the user leaves it for the home page. Kept free of the stores: the auth
// store reads it.

export const JOIN_TOKEN_KEY = 'join_token';
const JOIN_BAND_KEY = 'join_band';
const JOIN_LOGO_KEY = 'join_band_logo';

/** The band an invitation link leads to: its name, and its logo if it has
 *  one. */
export interface InvitationBand {
    name: string;
    logo: string | null;
}

/** Remember an invitation link while the user signs in, with the band's name
 *  and logo, so the steps on the way can show what they are for. */
export function rememberInvitation(token: string, band: InvitationBand): void {
    sessionStorage.setItem(JOIN_TOKEN_KEY, token);
    sessionStorage.setItem(JOIN_BAND_KEY, band.name);
    if (band.logo) sessionStorage.setItem(JOIN_LOGO_KEY, band.logo);
    else sessionStorage.removeItem(JOIN_LOGO_KEY);
}

/** Forget the invitation once the band is joined, once its link is dead, or
 *  once the user leaves it: "Not now", or the home page. */
export function forgetInvitation(): void {
    sessionStorage.removeItem(JOIN_TOKEN_KEY);
    sessionStorage.removeItem(JOIN_BAND_KEY);
    sessionStorage.removeItem(JOIN_LOGO_KEY);
}

/** Where to sign in: the invitation link in progress, or the home page. */
export function signInHref(): string {
    const token = sessionStorage.getItem(JOIN_TOKEN_KEY);
    return token ? `/join/${token}` : '/';
}

/** The band an invitation link in progress leads to, if any. */
export function invitationBand(): InvitationBand | null {
    if (!sessionStorage.getItem(JOIN_TOKEN_KEY)) return null;
    const name = sessionStorage.getItem(JOIN_BAND_KEY);
    if (!name) return null;
    return { name, logo: sessionStorage.getItem(JOIN_LOGO_KEY) };
}
