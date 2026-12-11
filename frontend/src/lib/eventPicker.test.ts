import { describe, expect, it } from 'vitest';
import { splitEventsForPicker } from './eventPicker';

const NOW = new Date('2026-06-15T12:00:00Z').getTime();

function at(iso: string) {
    return { id: iso, start_date: iso };
}

describe('splitEventsForPicker', () => {
    it('puts the most recent past event first', () => {
        const { past } = splitEventsForPicker(
            [
                at('2026-01-10T20:00:00Z'),
                at('2026-06-14T20:00:00Z'),
                at('2026-03-02T20:00:00Z'),
            ],
            NOW,
        );

        expect(past.map((event) => event.id)).toEqual([
            '2026-06-14T20:00:00Z',
            '2026-03-02T20:00:00Z',
            '2026-01-10T20:00:00Z',
        ]);
    });

    it('puts the soonest upcoming event first', () => {
        const { upcoming } = splitEventsForPicker(
            [at('2026-12-24T20:00:00Z'), at('2026-06-20T20:00:00Z')],
            NOW,
        );

        expect(upcoming.map((event) => event.id)).toEqual([
            '2026-06-20T20:00:00Z',
            '2026-12-24T20:00:00Z',
        ]);
    });

    it('counts an event starting right now as upcoming', () => {
        const { past, upcoming } = splitEventsForPicker(
            [at('2026-06-15T12:00:00Z')],
            NOW,
        );

        expect(past).toEqual([]);
        expect(upcoming).toHaveLength(1);
    });

    it('keeps an all-day event of today with the upcoming ones', () => {
        const today = {
            ...at('2026-06-15T00:00:00Z'),
            all_day: true,
        };

        expect(splitEventsForPicker([today], NOW).upcoming).toEqual([today]);
    });

    it('returns two empty groups for an empty list', () => {
        expect(splitEventsForPicker([], NOW)).toEqual({
            past: [],
            upcoming: [],
        });
    });
});
