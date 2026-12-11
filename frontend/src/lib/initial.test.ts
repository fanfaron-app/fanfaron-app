import { afterEach, describe, expect, it, vi } from 'vitest';
import { initial } from './initial';

afterEach(() => {
    vi.unstubAllGlobals();
    vi.resetModules();
});

describe('initial', () => {
    it('is the first letter in upper case', () => {
        expect(initial('fanfare des Cuivres')).toBe('F');
    });

    it('keeps an accented letter', () => {
        expect(initial('éclat de cuivre')).toBe('É');
    });

    it('keeps an emoji whole', () => {
        expect(initial('🎺 Les Cuivres')).toBe('🎺');
    });

    it('keeps a flag whole', () => {
        expect(initial('🇫🇷 Brass')).toBe('🇫🇷');
    });

    it('skips leading spaces', () => {
        expect(initial('  Brass')).toBe('B');
    });

    it('is empty for an empty name', () => {
        expect(initial('')).toBe('');
    });

    it('keeps an emoji whole without Intl.Segmenter', async () => {
        vi.stubGlobal('Intl', { ...Intl, Segmenter: undefined });
        vi.resetModules();
        const { initial: withoutSegmenter } = await import('./initial');
        expect(withoutSegmenter('🎺 Les Cuivres')).toBe('🎺');
        expect(withoutSegmenter('brass')).toBe('B');
    });
});
