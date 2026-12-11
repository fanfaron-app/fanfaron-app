/**
 * Where a character of a text area sits on screen, so a list can open under
 * the caret. A text area does not tell, so the text is laid out again in a
 * hidden copy of the field and measured there.
 */

// What changes where the text wraps.
const COPIED = [
    'boxSizing',
    'width',
    'borderTopWidth',
    'borderRightWidth',
    'borderBottomWidth',
    'borderLeftWidth',
    'paddingTop',
    'paddingRight',
    'paddingBottom',
    'paddingLeft',
    'fontStyle',
    'fontVariant',
    'fontWeight',
    'fontStretch',
    'fontSize',
    'lineHeight',
    'fontFamily',
    'textAlign',
    'textTransform',
    'textIndent',
    'letterSpacing',
    'wordSpacing',
    'tabSize',
] as const;

/** Lay text out in `copy` the way `field` does: same box, same font. */
export function copyTextLayout(
    field: HTMLTextAreaElement,
    copy: HTMLElement,
): void {
    const style = getComputedStyle(field);
    for (const name of COPIED) copy.style[name] = style[name];
    copy.style.borderStyle = 'solid';
    copy.style.borderColor = 'transparent';
    // The field's scroll bar takes width from the text: the copy makes room.
    const bar =
        field.offsetWidth -
        field.clientWidth -
        Number.parseFloat(style.borderLeftWidth) -
        Number.parseFloat(style.borderRightWidth);
    copy.style.paddingRight = `${Number.parseFloat(style.paddingRight) + bar}px`;
}

/** The top, left and line height of a character, in pixels from the field's
 *  top left corner, once the field's own scroll is taken off. */
export function caretPosition(
    field: HTMLTextAreaElement,
    index: number,
): { top: number; left: number; height: number } {
    const style = getComputedStyle(field);
    const copy = document.createElement('div');
    copyTextLayout(field, copy);
    copy.style.position = 'absolute';
    copy.style.visibility = 'hidden';
    copy.style.top = '0';
    copy.style.left = '-9999px';
    copy.style.whiteSpace = 'pre-wrap';
    copy.style.overflowWrap = 'break-word';
    copy.style.overflow = 'hidden';
    copy.textContent = field.value.slice(0, index);
    const mark = document.createElement('span');
    // Something to measure even at the very end of the text.
    mark.textContent = field.value.slice(index, index + 1) || '.';
    copy.append(mark);
    document.body.append(copy);
    const fontSize = Number.parseFloat(style.fontSize);
    const height = Number.parseFloat(style.lineHeight) || fontSize * 1.2;
    // offsetTop starts inside the copy's border, the caller counts from outside.
    const position = {
        top:
            mark.offsetTop +
            Number.parseFloat(style.borderTopWidth) -
            field.scrollTop,
        left:
            mark.offsetLeft +
            Number.parseFloat(style.borderLeftWidth) -
            field.scrollLeft,
        height,
    };
    copy.remove();
    return position;
}
