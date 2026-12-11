import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { instrumentPattern } from '../../scripts/instrument-pattern.ts';

describe('instrument pattern', () => {
    it('matches the instrument icons', () => {
        // Failing here means an icon changed: run
        // `node scripts/instrument-pattern.ts` and commit the new file.
        const file = readFileSync(
            join(import.meta.dirname, '../../static/instrument-pattern.svg'),
            'utf8',
        );
        expect(instrumentPattern()).toBe(file);
    });
});
