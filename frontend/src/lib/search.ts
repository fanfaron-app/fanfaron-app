/**
 * Case- and accent-insensitive form of a string, for matching typed text against
 * a list held in memory. Mirrors the `unaccent` the backend searches with, so
 * typing "repetition" still finds "Répétition".
 */
export function foldText(value: string): string {
    return value
        .normalize('NFKD')
        .replace(/\p{Diacritic}/gu, '')
        .toLowerCase();
}
