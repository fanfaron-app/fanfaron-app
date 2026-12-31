import { afterEach, expect, test, vi } from 'vitest';
import {
    CLOSE_SHARE,
    closesOnRelease,
    dragOffset,
    dragToClose,
    type Edge,
    FLING_SPEED,
    releaseSpeed,
} from '#lib/sheet-drag.ts';

test('a bottom sheet follows a finger moving down', () => {
    expect(dragOffset(40, 'bottom')).toBe(40);
});

test('a bottom sheet does not move up past its place', () => {
    expect(dragOffset(-40, 'bottom')).toBe(0);
});

test('a top sheet follows a finger moving up', () => {
    expect(dragOffset(-40, 'top')).toBe(40);
});

test('a top sheet does not move down past its place', () => {
    expect(dragOffset(40, 'top')).toBe(0);
});

test('a sheet dragged past a quarter of its height closes', () => {
    expect(closesOnRelease(400 * CLOSE_SHARE + 1, 400, 0)).toBe(true);
});

test('a sheet dragged a little and released slowly goes back', () => {
    expect(closesOnRelease(400 * CLOSE_SHARE - 1, 400, 0.1)).toBe(false);
});

test('a short fling closes the sheet', () => {
    expect(closesOnRelease(20, 400, FLING_SPEED + 0.1)).toBe(true);
});

test('the release speed is measured over the last stretch only', () => {
    const samples = [
        { time: 0, offset: 0 },
        { time: 500, offset: 10 },
        { time: 560, offset: 70 },
    ];
    expect(releaseSpeed(samples, 560)).toBe(1);
});

test('a single sample has no speed', () => {
    expect(releaseSpeed([{ time: 10, offset: 30 }], 10)).toBe(0);
});

test('no samples have no speed', () => {
    expect(releaseSpeed([], 10)).toBe(0);
});

/** A stand-in for the sheet's panel: the parts of an element the drag uses. */
class FakePanel extends EventTarget {
    dataset: Record<string, string> = {};
    props = new Map<string, string>();
    style = {
        setProperty: (name: string, value: string) =>
            this.props.set(name, value),
        removeProperty: (name: string) => this.props.delete(name),
    };
    offsetHeight = 400;
    captured: number | null = null;

    /** Record which pointer the panel captured. */
    setPointerCapture(id: number) {
        this.captured = id;
    }
}

/** A pointer event at a vertical position and a time. */
function pointer(
    type: string,
    y: number,
    {
        x = 0,
        time = 0,
        grab = true,
        target = {
            closest: () => (grab ? { dataset: { sheetGrab: '' } } : null),
        } as object,
    } = {},
): Event {
    const event = new Event(type, { cancelable: true });
    Object.defineProperties(event, {
        pointerId: { value: 1 },
        isPrimary: { value: true },
        button: { value: 0 },
        clientX: { value: x },
        clientY: { value: y },
        timeStamp: { value: time },
        target: { value: target },
    });
    return event;
}

/** A click, from a pointer unless `detail` is 0 (the keyboard). */
function click(detail = 1): Event {
    const event = new Event('click', { cancelable: true });
    Object.defineProperty(event, 'detail', { value: detail });
    return event;
}

/** A panel with the drag on it, in a window with no rail or with one. */
function setup(edge: Edge = 'bottom', rail = false) {
    vi.stubGlobal('window', { matchMedia: () => ({ matches: rail }) });
    const panel = new FakePanel();
    const close = vi.fn();
    const cleanup = dragToClose(
        panel as unknown as HTMLElement,
        () => edge,
        close,
    );
    /** Press at 100, move through `moves`, release at the last one. */
    const gesture = (moves: number[], step = 50) => {
        panel.dispatchEvent(pointer('pointerdown', 100));
        for (const [i, y] of moves.entries()) {
            panel.dispatchEvent(
                pointer('pointermove', y, { time: (i + 1) * step }),
            );
        }
        panel.dispatchEvent(
            pointer('pointerup', moves.at(-1) ?? 100, {
                time: (moves.length + 1) * step,
            }),
        );
    };
    return { panel, close, cleanup, gesture };
}

afterEach(() => {
    vi.unstubAllGlobals();
});

test('the sheet follows the finger from where the drag starts', () => {
    const { panel } = setup();
    panel.dispatchEvent(pointer('pointerdown', 100));
    panel.dispatchEvent(pointer('pointermove', 110, { time: 10 }));
    expect(panel.props.get('--sheet-drag')).toBe('0px');
    panel.dispatchEvent(pointer('pointermove', 150, { time: 20 }));
    expect(panel.props.get('--sheet-drag')).toBe('40px');
    expect(panel.dataset.dragging).toBe('');
    expect(panel.captured).toBe(1);
});

test('a finger that slips on a button in the title keeps its click', () => {
    const { panel } = setup('top');
    const target = { closest: () => ({ dataset: {} }) };
    panel.dispatchEvent(pointer('pointerdown', 100, { target }));
    panel.dispatchEvent(pointer('pointermove', 60, { time: 10 }));
    panel.dispatchEvent(pointer('pointerup', 60, { time: 20 }));
    expect(panel.dataset.dragging).toBeUndefined();
    const press = click();
    panel.dispatchEvent(press);
    expect(press.defaultPrevented).toBe(false);
});

test('a top sheet moves up', () => {
    const { panel } = setup('top');
    panel.dispatchEvent(pointer('pointerdown', 100));
    panel.dispatchEvent(pointer('pointermove', 90, { time: 10 }));
    panel.dispatchEvent(pointer('pointermove', 50, { time: 20 }));
    expect(panel.props.get('--sheet-drag')).toBe('-40px');
});

test('a long drag closes the sheet and hands it back to the stylesheet', () => {
    const { panel, close, gesture } = setup();
    gesture([110, 200, 300]);
    expect(close).toHaveBeenCalledOnce();
    expect(panel.dataset.dragging).toBeUndefined();
    expect(panel.props.size).toBe(0);
});

test('a short slow drag goes back, and its click does not close', () => {
    const { panel, close, gesture } = setup();
    gesture([110, 120, 130], 200);
    expect(close).not.toHaveBeenCalled();
    const late = click();
    panel.dispatchEvent(late);
    expect(late.defaultPrevented).toBe(true);
});

test('a click from the keyboard after a drag goes through', () => {
    const { panel, gesture } = setup();
    gesture([110, 120, 130], 200);
    const keyboard = click(0);
    panel.dispatchEvent(keyboard);
    expect(keyboard.defaultPrevented).toBe(false);
});

test('the next press lets clicks through again', () => {
    const { panel, gesture } = setup();
    gesture([110, 120, 130], 200);
    panel.dispatchEvent(pointer('pointerdown', 100));
    const next = click();
    panel.dispatchEvent(next);
    expect(next.defaultPrevented).toBe(false);
});

test('a tap is not a drag', () => {
    const { panel, close, gesture } = setup();
    gesture([102]);
    expect(close).not.toHaveBeenCalled();
    expect(panel.dataset.dragging).toBeUndefined();
    const tap = click();
    panel.dispatchEvent(tap);
    expect(tap.defaultPrevented).toBe(false);
});

test('a move away from the edge does not start a drag', () => {
    const { panel } = setup();
    panel.dispatchEvent(pointer('pointerdown', 100));
    panel.dispatchEvent(pointer('pointermove', 80, { time: 10 }));
    expect(panel.dataset.dragging).toBeUndefined();
});

test('a sideways move gives up the drag', () => {
    const { panel } = setup();
    panel.dispatchEvent(pointer('pointerdown', 100));
    panel.dispatchEvent(pointer('pointermove', 104, { x: 20, time: 10 }));
    panel.dispatchEvent(pointer('pointermove', 200, { x: 20, time: 20 }));
    expect(panel.dataset.dragging).toBeUndefined();
});

test('a press outside the grab parts does not drag', () => {
    const { panel } = setup();
    panel.dispatchEvent(pointer('pointerdown', 100, { grab: false }));
    panel.dispatchEvent(pointer('pointermove', 200, { time: 10 }));
    expect(panel.dataset.dragging).toBeUndefined();
});

test('a dialog beside the rail does not drag', () => {
    const { panel } = setup('bottom', true);
    panel.dispatchEvent(pointer('pointerdown', 100));
    panel.dispatchEvent(pointer('pointermove', 200, { time: 10 }));
    expect(panel.dataset.dragging).toBeUndefined();
});

test('a release without a press is ignored', () => {
    const { panel, close } = setup();
    panel.dispatchEvent(pointer('pointerup', 300));
    expect(close).not.toHaveBeenCalled();
});

test('a lost pointer puts the sheet back without closing it', () => {
    const { panel, close } = setup();
    panel.dispatchEvent(pointer('pointerdown', 100));
    panel.dispatchEvent(pointer('pointermove', 110, { time: 10 }));
    panel.dispatchEvent(pointer('pointermove', 300, { time: 20 }));
    panel.dispatchEvent(pointer('lostpointercapture', 300, { target: panel }));
    expect(close).not.toHaveBeenCalled();
    expect(panel.dataset.dragging).toBeUndefined();
    expect(panel.props.size).toBe(0);
});

test('the pressed part losing the pointer to the panel keeps the drag', () => {
    const { panel } = setup();
    panel.dispatchEvent(pointer('pointerdown', 100));
    panel.dispatchEvent(pointer('pointermove', 110, { time: 10 }));
    panel.dispatchEvent(pointer('lostpointercapture', 110));
    panel.dispatchEvent(pointer('pointermove', 150, { time: 20 }));
    expect(panel.props.get('--sheet-drag')).toBe('40px');
});

test('a cancelled pointer puts the sheet back', () => {
    const { panel } = setup();
    panel.dispatchEvent(pointer('pointerdown', 100));
    panel.dispatchEvent(pointer('pointermove', 110, { time: 10 }));
    panel.dispatchEvent(pointer('pointercancel', 110));
    expect(panel.dataset.dragging).toBeUndefined();
});

test('the cleanup stops the drag', () => {
    const { panel, cleanup, gesture, close } = setup();
    cleanup();
    gesture([110, 200, 300]);
    expect(close).not.toHaveBeenCalled();
});

test('a finger that stopped before release is not a fling', () => {
    expect(
        releaseSpeed(
            [
                { time: 90, offset: 30 },
                { time: 100, offset: 60 },
            ],
            170,
        ),
    ).toBeLessThan(FLING_SPEED);
});
