/** How an event's musician list is grouped. */
export type MusiciansView = 'sections' | 'answers' | 'meals';

/** The view of the musician list, shared by the list shown and the previews
 *  of the events beside it: a swipe keeps the view from one event to the
 *  next. */
export const musiciansView = $state<{ value: MusiciansView }>({
    value: 'sections',
});

/** The view a link asks for with `?view=`, or the sections by default. */
export function askedView(param: string | null): MusiciansView {
    return param === 'answers' || param === 'meals' ? param : 'sections';
}
