import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { parseThemeMode, THEME_STORAGE_KEY } from './theme';

describe('parseThemeMode', () => {
    it('keeps a forced mode', () => {
        expect(parseThemeMode('light')).toBe('light');
        expect(parseThemeMode('dark')).toBe('dark');
    });

    it('follows the system for anything else', () => {
        expect(parseThemeMode(null)).toBe('auto');
        expect(parseThemeMode('auto')).toBe('auto');
        expect(parseThemeMode('sepia')).toBe('auto');
    });
});

describe('static/boot.js: theme', () => {
    // It runs before the app, so it cannot import the key: it repeats it.
    const script = readFileSync(
        join(import.meta.dirname, '../../static/boot.js'),
        'utf-8',
    );

    it('reads the key the app writes', () => {
        expect(script).toContain(`'${THEME_STORAGE_KEY}'`);
    });

    it('applies the same forced modes', () => {
        expect(script).toContain("mode === 'light' || mode === 'dark'");
    });
});
