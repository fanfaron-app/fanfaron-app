import type { Locator, Page } from '@playwright/test';

/**
 * The picker sheet currently open. Every picker on a page keeps its sheet
 * mounted and hidden, so the one that answers is the one Zag marks open — and
 * `aria-modal` is what separates it from a popover, which carries
 * `role="dialog"` and `data-state="open"` just the same.
 */
export function openSheet(page: Page): Locator {
    return page.locator(
        '[role="dialog"][data-state="open"][aria-modal="true"]',
    );
}

/** Escape `text` for use in a regular expression. */
export function escapeRegExp(text: string): string {
    return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * The trigger of the picker field with this label. It reads as the label
 * then the chosen value, such as "Garment size Not specified".
 */
export function pickerField(page: Page, label: string): Locator {
    return page
        .getByRole('button', {
            name: new RegExp(`^${escapeRegExp(label)}( |$)`),
        })
        .and(page.locator('[aria-haspopup="dialog"]'));
}

/** Choose `value` in the picker field with this label. */
export async function pickInField(
    page: Page,
    label: string,
    value: string,
): Promise<void> {
    await pickerField(page, label).click();
    await openSheet(page)
        .getByRole('button')
        .filter({ has: page.getByText(value, { exact: true }) })
        .click();
}
