/** Headers a step needs when it writes through the API rather than the UI.
 *
 * Playwright's request context carries the browser's cookies but none of its
 * fetch metadata, so a write issued from a step looks to the API exactly like
 * one forged from another site — and is refused with a 403. These calls stand
 * in for the app itself, so they say so, the same way the backend's own test
 * client does.
 */
export const AS_THE_APP = { 'Sec-Fetch-Site': 'same-origin' };
