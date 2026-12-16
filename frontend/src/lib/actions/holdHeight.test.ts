import { expect, it } from 'vitest';
import { holdHeight } from './holdHeight';

/** Just enough of an element for the attachment: events, a style, a height. */
class FakeElement extends EventTarget {
    offsetHeight = 300;
    props = new Map<string, string>();
    style = {
        setProperty: (name: string, value: string) => {
            this.props.set(name, value);
        },
        removeProperty: (name: string) => {
            this.props.delete(name);
        },
    };
}

/** Attach to a fake element and return it, with what undoes the attachment. */
function attach(...args: Parameters<typeof holdHeight>) {
    const node = new FakeElement();
    const undo = holdHeight(...args)(node as unknown as HTMLElement);
    return { node, undo };
}

it('holds the height at the first use', () => {
    const { node } = attach(true, true);
    expect(node.props.has('--held-height')).toBe(false);
    node.dispatchEvent(new Event('pointerdown'));
    expect(node.props.get('--held-height')).toBe('300px');
    node.offsetHeight = 120;
    node.dispatchEvent(new Event('input'));
    expect(node.props.get('--held-height')).toBe('300px');
});

it('does not hold while the list is not whole', () => {
    let whole = false;
    const { node } = attach(true, true, () => whole);
    node.dispatchEvent(new Event('keydown'));
    expect(node.props.has('--held-height')).toBe(false);
    whole = true;
    node.dispatchEvent(new Event('keydown'));
    expect(node.props.get('--held-height')).toBe('300px');
});

it('clears an old height on opening, holding or not', () => {
    const node = new FakeElement();
    node.props.set('--held-height', '448px');
    holdHeight(true, false)(node as unknown as HTMLElement);
    expect(node.props.has('--held-height')).toBe(false);
    node.dispatchEvent(new Event('pointerdown'));
    expect(node.props.has('--held-height')).toBe(false);
});

it('keeps the height while closing', () => {
    const node = new FakeElement();
    node.props.set('--held-height', '448px');
    holdHeight(false, true)(node as unknown as HTMLElement);
    expect(node.props.get('--held-height')).toBe('448px');
});

it('stops listening once undone', () => {
    const { node, undo } = attach(true, true);
    if (typeof undo === 'function') undo();
    node.dispatchEvent(new Event('pointerdown'));
    expect(node.props.has('--held-height')).toBe(false);
});
