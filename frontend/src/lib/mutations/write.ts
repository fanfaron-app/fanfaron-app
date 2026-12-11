import type { QueryKey } from '@tanstack/svelte-query';
import { apiFetch } from '#lib/api.ts';
import { rejectWrite, WriteError } from '#lib/errors.ts';
import { followUp } from '#lib/query.ts';
import { apiUpload, type UploadOptions } from '#lib/upload.ts';
import type { UploadTracker } from '#lib/upload-progress.svelte.ts';

type Method = 'POST' | 'PUT' | 'PATCH' | 'DELETE';

/**
 * Send a write to the API and return its answer, or undefined when it has
 * none. A refusal rejects with its body and status (WriteError), so the
 * screen shows the message of its code. A request that never got an answer
 * rejects as is.
 */
export async function writeJson<T = undefined>(
    method: Method,
    path: string,
    body?: unknown,
): Promise<T> {
    const response = await apiFetch(
        path,
        body === undefined
            ? { method }
            : {
                  method,
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify(body),
              },
    );
    return readAnswer<T>(response);
}

/** Delete what a path points to. Something already gone counts as deleted:
 *  another member may have deleted it first. */
export async function writeDelete(path: string): Promise<undefined> {
    try {
        await writeJson('DELETE', path);
    } catch (err) {
        if (!(err instanceof WriteError && err.status === 404)) throw err;
    }
    return undefined;
}

/** Send a form with files, with its upload progress, and return its answer.
 *  It rejects as writeJson does. */
export async function writeForm<T = undefined>(
    path: string,
    form: FormData,
    options?: UploadOptions,
): Promise<T> {
    return readAnswer<T>(await apiUpload(path, form, options));
}

/** The answer of a write, or undefined when it has none. A refusal rejects
 *  with its body and status. */
async function readAnswer<T>(response: Response): Promise<T> {
    if (!response.ok) await rejectWrite(response);
    const text = await response.text();
    return (text ? JSON.parse(text) : undefined) as T;
}

/** Send a form with files and show its progress. The progress bar goes away
 *  as soon as the upload ends, before the screen moves on. */
export async function uploadForm<T = undefined>(
    path: string,
    form: FormData,
    upload: UploadTracker,
    method: 'POST' | 'PATCH' = 'POST',
): Promise<T> {
    upload.start();
    try {
        return await writeForm<T>(path, form, {
            method,
            onProgress: upload.report,
        });
    } finally {
        upload.reset();
    }
}

/** What the screen does once a write succeeded, such as navigating. */
export type Then<T> = (answer: T) => Promise<unknown>;

/**
 * The queries a write changes, and the screen's next step. That step runs
 * last, and its failure does not fail the write (followUp). Spread it into the
 * options: a screen that sets its own `meta` or `onSuccess` replaces these.
 */
export function thenNext<T>(invalidates: readonly QueryKey[], then: Then<T>) {
    return {
        meta: { invalidates },
        onSuccess: (answer: T) => followUp(then(answer)),
    };
}
