import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { params } from './params';

// The pages the backend links to, in e-mails, notifications, exports and short
// links. backend/tests/test_app_paths.py keeps the list in step with the
// backend.
const LISTED = readFileSync(
    join(import.meta.dirname, '../../backend/tests/data/app-paths.txt'),
    'utf-8',
)
    .split('\n')
    .filter((line) => line && !line.startsWith('#'));

const PAGES = Object.keys(import.meta.glob('/src/routes/**/+page.svelte'));

/** The segments of a page's route: groups such as `(protected)` left out. */
function routeSegments(page: string): string[] {
    return page
        .replace(/^\/src\/routes/, '')
        .replace(/\/\+page\.svelte$/, '')
        .split('/')
        .filter((segment) => segment && !/^\(.*\)$/.test(segment));
}

/** Whether a param matcher of `params.ts` accepts a value. */
function accepts(matcher: keyof typeof params, value: string): boolean {
    const result = params[matcher]['~standard'].validate(value);
    return !('issues' in result && result.issues);
}

/** Whether one segment of a listed path fits one segment of a route. A
 *  placeholder needs a parameter. A fixed word needs the same word, or a
 *  parameter that accepts it. */
function fits(listed: string, route: string): boolean {
    const param = /^\[(\w+)(?:=(\w+))?\]$/.exec(route);
    if (/^\{\w+\}$/.test(listed)) return param !== null;
    if (!param) return listed === route;
    const matcher = param[2] as keyof typeof params | undefined;
    return matcher === undefined || accepts(matcher, listed);
}

/** The route files a listed path leads to. */
function pagesFor(path: string): string[] {
    const segments = path.split('/').filter(Boolean);
    return PAGES.filter((page) => {
        const route = routeSegments(page);
        return (
            route.length === segments.length &&
            route.every((segment, i) => fits(segments[i], segment))
        );
    });
}

describe('pages the backend links to', () => {
    it.each(LISTED)('%s is a page of the app', (path) => {
        expect(pagesFor(path)).not.toEqual([]);
    });

    it('take short links with exactly the backend letters', () => {
        const backend = LISTED.flatMap(
            (line) => /^\/(\w)\/\{code\}$/.exec(line)?.[1] ?? [],
        );
        const accepted = [...'abcdefghijklmnopqrstuvwxyz'].filter((letter) =>
            accepts('share', letter),
        );

        expect(accepted).toEqual(backend.sort());
    });
});
