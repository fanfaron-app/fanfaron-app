import { describe, expect, it } from 'vitest';
import { Pending } from '#lib/pending.svelte.ts';

/** A task that ends when the test says so. */
function task() {
    let end = () => {};
    const done = new Promise<void>((resolve) => {
        end = resolve;
    });
    return { run: () => done, end };
}

describe('Pending', () => {
    it('waits while the task runs', async () => {
        const pending = new Pending();
        const { run, end } = task();
        const running = pending.run('a', run);
        expect(pending.has('a')).toBe(true);
        expect(pending.has('b')).toBe(false);
        end();
        await running;
        expect(pending.has('a')).toBe(false);
    });

    it('waits until the last of two tries ends', async () => {
        const pending = new Pending();
        const first = task();
        const second = task();
        const one = pending.run('a', first.run);
        const two = pending.run('a', second.run);
        first.end();
        await one;
        expect(pending.has('a')).toBe(true);
        second.end();
        await two;
        expect(pending.has('a')).toBe(false);
    });

    it('stops waiting when the task fails', async () => {
        const pending = new Pending();
        await expect(
            pending.run('a', () => Promise.reject(new Error('stalled'))),
        ).rejects.toThrow('stalled');
        expect(pending.has('a')).toBe(false);
    });
});
