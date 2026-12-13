import { formatWeekday } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';

// Fixed, non-customizable set of event types. Kept in sync with the backend
// EventType enum (fanfaron.models.base.EventType).
export const EVENT_TYPES = [
    'CONTRACT',
    'BUSKING',
    'VOLUNTEER',
    'REHEARSAL',
    'RESIDENCY',
    'FESTIVAL',
    'INTER_FANFARE',
] as const;

export type EventType = (typeof EVENT_TYPES)[number];

const LABELS: Record<EventType, () => string> = {
    CONTRACT: m.eventType_contract,
    BUSKING: m.eventType_busking,
    VOLUNTEER: m.eventType_volunteer,
    REHEARSAL: m.eventType_rehearsal,
    RESIDENCY: m.eventType_residency,
    FESTIVAL: m.eventType_festival,
    INTER_FANFARE: m.eventType_interFanfare,
};

// The types an audience comes to: a new event of one of them starts on the
// band's public calendar. Kept in sync with the backend's PUBLIC_BY_DEFAULT
// (fanfaron.models.event_type).
const PUBLIC_BY_DEFAULT: ReadonlySet<string> = new Set([
    'BUSKING',
    'FESTIVAL',
    'CONTRACT',
]);

/** Whether a new event of this type starts on the band's public calendar. */
export function publicByDefault(value: string | null | undefined): boolean {
    return !!value && PUBLIC_BY_DEFAULT.has(value);
}

/** Localized display label for an event type value, falling back to the raw value. */
export function eventTypeLabel(value: string | null | undefined): string {
    if (!value) return '';
    return LABELS[value as EventType]?.() ?? value;
}

/** Display label for an event: its name, else its type label, else a generic fallback. */
export function eventLabel(event: {
    name?: string | null;
    event_type?: string | null;
}): string {
    const name = event.name?.trim();
    if (name) return name;
    return eventTypeLabel(event.event_type) || m.events_untitled();
}

/** Display label for an event where it shows alone, out of its group: after
 *  its group's name, "Dunkirk carnival · Concert". "Concert" alone says
 *  little. Within the group, the plain label is enough. */
export function groupedLabel(event: {
    name?: string | null;
    event_type?: string | null;
    group?: { name: string } | null;
}): string {
    const label = eventLabel(event);
    return event.group ? `${event.group.name} · ${label}` : label;
}

/** Display label for an event the API refers to by its own name and type:
 *  a claim's event, a conflict. It shows out of its group, so after the
 *  group's name when the API gives it. A copy cached before the API sent `event_type`
 *  holds the label in `event_name` already. */
export function eventRefLabel(ref: {
    event_name: string | null;
    event_type?: string | null;
    event_group_name?: string | null;
}): string {
    return groupedLabel({
        name: ref.event_name,
        event_type: ref.event_type,
        group: ref.event_group_name ? { name: ref.event_group_name } : null,
    });
}

/** The type to show beside an event's name, or nothing when the label is
 *  already the type, or the name says the same. */
export function shownType(event: {
    name?: string | null;
    event_type?: string | null;
}): string {
    const name = event.name?.trim().toLocaleLowerCase();
    const type = eventTypeLabel(event.event_type);
    if (!name || !type || name === type.toLocaleLowerCase()) return '';
    return type;
}

/** An event's label with its day: several events share a label ("Rehearsal",
 *  or a name the band gives every year), and the day tells them apart. It
 *  shows out of its group, so after the group's name. */
export function eventLabelWithDay(event: {
    name?: string | null;
    event_type?: string | null;
    group?: { name: string } | null;
    start_date: string;
    all_day?: boolean;
}): string {
    return m.events_labelOnDay({
        label: groupedLabel(event),
        day: formatWeekday(event.start_date, event.all_day),
    });
}

/** Filter/select options shaped as { id, name } to match the generic list components. */
export function eventTypeOptions(): { id: string; name: string }[] {
    return EVENT_TYPES.map((value) => ({
        id: value,
        name: eventTypeLabel(value),
    }));
}
