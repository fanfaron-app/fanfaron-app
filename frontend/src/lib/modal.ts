// Helpers to detect an open overlay so pull-to-refresh and swipe navigation can
// bow out underneath it. Skeleton/Zag dialogs (ConfirmDialog, Modal…) keep their
// content node mounted with `aria-modal="true"` even while closed, toggling only
// `data-state` (open/closed) and visibility — so we must match on the open state,
// not on `aria-modal` alone, or a merely-mounted dialog would block forever.
// Popovers/tooltips keep `role="dialog"` without `aria-modal`, so they are
// ignored on purpose. A modal popover sets it and is matched on purpose: the
// menu form of PickerSheet stops swipe and pull-to-refresh that way.
const MODAL_SELECTOR = '[aria-modal="true"][data-state="open"]';

function matches(selector: string): boolean {
    return (
        typeof document !== 'undefined' && !!document.querySelector(selector)
    );
}

// A Skeleton/Zag modal dialog is open. Native <dialog> elements are excluded on
// purpose: the full-screen partition viewer uses one and relies on its touch
// events bubbling to the enclosing SwipeContainer, so a touch guard must not
// treat it as a blocker — it would kill the viewer's own swipe.
export function isModalOpen(): boolean {
    return matches(MODAL_SELECTOR);
}

// As isModalOpen(), plus a native <dialog open> (the full-screen viewer opened
// with showModal()). Use where the viewer itself must suppress the behavior:
// pull-to-refresh and desktop arrow-key navigation.
export function isOverlayOpen(): boolean {
    return matches(`dialog[open], ${MODAL_SELECTOR}`);
}
