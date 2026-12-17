import { SvelteMap } from 'svelte/reactivity';

/**
 * Things that wait on a task, such as files on their way to the device. A
 * tap again starts another try, so a stalled one never blocks a retry. Each
 * thing waits while any of its tries runs.
 */
export class Pending {
    #tries = new SvelteMap<string, number>();

    /** Whether `id` waits on a task. */
    has(id: string): boolean {
        return this.#tries.has(id);
    }

    /** Run `task` for `id`, which waits until the task ends. */
    async run<T>(id: string, task: () => Promise<T>): Promise<T> {
        this.#tries.set(id, (this.#tries.get(id) ?? 0) + 1);
        try {
            return await task();
        } finally {
            const left = (this.#tries.get(id) ?? 1) - 1;
            if (left > 0) this.#tries.set(id, left);
            else this.#tries.delete(id);
        }
    }
}
