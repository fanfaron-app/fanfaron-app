import { type EventDates, isUpcoming } from '#lib/eventDates.ts';

export type PickerEvent = EventDates;

/**
 * Split a picker's events into the two groups a form offers, past first: a claim
 * almost always follows an event that already happened, so last week's concert
 * has to be reachable without crossing the whole season ahead of it.
 */
export function splitEventsForPicker<T extends PickerEvent>(
    events: T[],
    now: number = Date.now(),
): { past: T[]; upcoming: T[] } {
    const time = (event: T) => new Date(event.start_date).getTime();
    const upcoming = (event: T) => isUpcoming(event, new Date(now));
    return {
        past: events
            .filter((event) => !upcoming(event))
            .sort((a, b) => time(b) - time(a)),
        upcoming: events.filter(upcoming).sort((a, b) => time(a) - time(b)),
    };
}
