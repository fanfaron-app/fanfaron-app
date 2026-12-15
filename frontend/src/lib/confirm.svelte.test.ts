import { describe, expect, it, vi } from 'vitest';
import { Confirmation } from '#lib/confirm.svelte.ts';

describe('Confirmation', () => {
    it('closes at once after an action that returns nothing', async () => {
        const confirmation = new Confirmation();
        const close = vi.fn();
        await confirmation.run(() => {}, close);
        expect(close).toHaveBeenCalledOnce();
        expect(confirmation.pending).toBe(false);
    });

    it('waits for an action that returns a promise, then closes', async () => {
        const confirmation = new Confirmation();
        const close = vi.fn();
        let finish = () => {};
        const done = new Promise<void>((resolve) => {
            finish = resolve;
        });
        const run = confirmation.run(() => done, close);
        expect(confirmation.pending).toBe(true);
        expect(close).not.toHaveBeenCalled();
        finish();
        await run;
        expect(confirmation.pending).toBe(false);
        expect(close).toHaveBeenCalledOnce();
    });

    it('stays open with the message an action resolves to', async () => {
        const confirmation = new Confirmation();
        const close = vi.fn();
        await confirmation.run(async () => 'Could not delete', close);
        expect(close).not.toHaveBeenCalled();
        expect(confirmation.error).toBe('Could not delete');
        expect(confirmation.pending).toBe(false);
    });

    it('does not run the action again while it is under way', async () => {
        const confirmation = new Confirmation();
        const action = vi.fn(() => new Promise<void>(() => {}));
        void confirmation.run(action, () => {});
        await confirmation.run(action, () => {});
        expect(action).toHaveBeenCalledOnce();
    });

    it('forgets the last error on a new run and on reset', async () => {
        const confirmation = new Confirmation();
        await confirmation.run(
            async () => 'Failed',
            () => {},
        );
        await confirmation.run(
            async () => {},
            () => {},
        );
        expect(confirmation.error).toBeNull();
        await confirmation.run(
            async () => 'Failed',
            () => {},
        );
        confirmation.reset();
        expect(confirmation.error).toBeNull();
    });
});
