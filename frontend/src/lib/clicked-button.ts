/** The button a click came from, for a menu to open under it. */
export function clickedButton(event: MouseEvent): HTMLElement | null {
    return event.currentTarget instanceof HTMLElement
        ? event.currentTarget
        : null;
}
