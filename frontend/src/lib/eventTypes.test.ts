import { afterEach, describe, expect, it } from 'vitest';
import {
    eventLabelWithDay,
    eventRefLabel,
    groupedLabel,
    publicByDefault,
    shownType,
} from './eventTypes';
import { baseLocale, overwriteGetLocale } from './paraglide/runtime.js';

// Noon UTC, the same day in Paris, where the tests run (vite.config.ts), and
// far enough ahead that its year always shows.
const START = '2099-03-10T12:00:00+00:00';

afterEach(() => {
    overwriteGetLocale(() => baseLocale);
});

describe('eventLabelWithDay', () => {
    it('gives a named event its day too', () => {
        overwriteGetLocale(() => 'en');
        expect(
            eventLabelWithDay({ name: 'Street Show', start_date: START }),
        ).toBe('Street Show on Tue, Mar 10, 2099');
    });

    it('tells a rehearsal with no name by its day', () => {
        overwriteGetLocale(() => 'en');
        expect(
            eventLabelWithDay({
                name: '',
                event_type: 'REHEARSAL',
                start_date: START,
            }),
        ).toBe('Rehearsal on Tue, Mar 10, 2099');
    });

    it('writes the day in the language of the sentence', () => {
        overwriteGetLocale(() => 'fr');
        expect(
            eventLabelWithDay({
                name: null,
                event_type: 'REHEARSAL',
                start_date: START,
            }),
        ).toBe('Répétition du mar. 10 mars 2099');
    });
});

describe('shownType', () => {
    it('shows the type of a named event', () => {
        overwriteGetLocale(() => 'fr');
        expect(shownType({ name: 'Mariage', event_type: 'CONTRACT' })).toBe(
            'Contrat',
        );
    });

    it('shows nothing when the label is already the type', () => {
        overwriteGetLocale(() => 'fr');
        expect(shownType({ name: null, event_type: 'REHEARSAL' })).toBe('');
    });

    it('shows nothing when the name says the same as the type', () => {
        overwriteGetLocale(() => 'fr');
        expect(shownType({ name: 'répétition', event_type: 'REHEARSAL' })).toBe(
            '',
        );
    });

    it('shows nothing for an event without a type', () => {
        expect(shownType({ name: 'Gig', event_type: null })).toBe('');
    });
});

describe('publicByDefault', () => {
    it('starts the events an audience comes to on the public calendar', () => {
        expect(publicByDefault('BUSKING')).toBe(true);
        expect(publicByDefault('FESTIVAL')).toBe(true);
        expect(publicByDefault('CONTRACT')).toBe(true);
    });

    it('keeps the others private, and an event with no type', () => {
        expect(publicByDefault('REHEARSAL')).toBe(false);
        expect(publicByDefault('RESIDENCY')).toBe(false);
        expect(publicByDefault('')).toBe(false);
        expect(publicByDefault(null)).toBe(false);
    });
});

describe('groupedLabel', () => {
    it('names an event after its group', () => {
        expect(
            groupedLabel({
                name: 'Concert',
                group: { name: 'Dunkirk carnival' },
            }),
        ).toBe('Dunkirk carnival · Concert');
    });

    it('leaves an event of no group as it is', () => {
        expect(groupedLabel({ name: 'Concert', group: null })).toBe('Concert');
    });
});

describe('eventRefLabel', () => {
    it('names the event after the group the API gives', () => {
        expect(
            eventRefLabel({
                event_name: 'Rennes',
                event_group_name: 'Brittany tour',
            }),
        ).toBe('Brittany tour · Rennes');
    });

    it('reads a copy cached before the API gave the group', () => {
        expect(eventRefLabel({ event_name: 'Rennes' })).toBe('Rennes');
    });
});

describe('eventLabelWithDay in a group', () => {
    it('names the event after its group, then gives its day', () => {
        overwriteGetLocale(() => 'en');
        expect(
            eventLabelWithDay({
                name: 'Concert',
                group: { name: 'Dunkirk carnival' },
                start_date: START,
            }),
        ).toBe('Dunkirk carnival · Concert on Tue, Mar 10, 2099');
    });
});
