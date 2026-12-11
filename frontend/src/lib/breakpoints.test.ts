import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { EXPANDED, MEDIUM } from './breakpoints';

const SRC = join(import.meta.dirname, '..');

/** Every .svelte/.ts/.css file under src/, excluding generated paraglide output. */
function sourceFiles(dir: string): string[] {
    return readdirSync(dir).flatMap((entry) => {
        const path = join(dir, entry);
        if (statSync(path).isDirectory()) {
            return entry === 'paraglide' ? [] : sourceFiles(path);
        }
        return /\.(svelte|ts|css)$/.test(entry) ? [path] : [];
    });
}

describe('breakpoints', () => {
    // `md` stays in the theme because Skeleton's typography.css needs it, which
    // leaves `md:` spendable in our own markup — and spending it is how one
    // 768px line came to decide both navigation and pane count. This is the
    // guard that keeps the alias from turning back into a habit.
    it('are never spent as Tailwind defaults in our own source', () => {
        const offenders = sourceFiles(SRC)
            .filter((path) => {
                const body = readFileSync(path, 'utf-8');
                // Deliberately not `sm:`/`lg:`: `@lg:` is a container query and
                // `size === 'sm'` is a prop. Only class-position prefixes match.
                return /(?:^|[\s"'`{])(?:sm|md|lg|xl|2xl):[a-z[!@-]/m.test(
                    body,
                );
            })
            .map((path) => path.slice(SRC.length + 1));
        expect(offenders).toEqual([]);
    });

    it('match the Material window size class lower bounds', () => {
        expect(MEDIUM).toBe(600);
        expect(EXPANDED).toBe(840);
    });
});
