Feature: Events

  Board members can create, edit, filter, and delete events.
  All musicians can view events and set their own attendance.

  Rule: Board members create and manage events

    @board
    Scenario: Board user sees New event button
      Given I am logged in as a board member
      And I navigate to the events page
      Then I see the "New event" link

    @board
    Scenario: Create an event
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "name" with "E2E Test Concert"
      And I fill in "start date" with "2027-06-15T20:00"
      And I fill in "location" with "Test Venue"
      And I click the "Create event" button
      Then I am on the "event" page
      And I see the heading "E2E Test Concert"
      And I see the text "Test Venue"

    @board
    Scenario: Create an event without a name
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "start date" with "2027-11-05T20:00"
      And I select "Rehearsal" from the "Event type" combobox
      And I click the "Create event" button
      Then I am on the "event" page
      And I see the heading "Rehearsal"

    # An all-day event has days and no time. The last day is optional: without
    # it, the event takes a single day.
    @board
    Scenario: Create an all-day event over several days
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "name" with "E2E Residency"
      And I switch on "All day"
      And I fill in "first day" with "2027-07-09"
      And I fill in "last day" with "2027-07-11"
      And I click the "Create event" button
      Then I am on the "event" page
      And I see the heading "E2E Residency"
      And I see the text "· 3 days"

    # Turning the switch off within the same edit brings back the times that
    # were typed, on the days chosen meanwhile.
    @board
    Scenario: Turning all day off brings the times back
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "start date" with "2027-07-09T21:30"
      And I switch on "All day"
      And I fill in "first day" with "2027-07-10"
      And I switch off "All day"
      Then the "start date" date field has value "2027-07-10T21:30"

    # Moving the start of a timed event moves its end too: the event keeps its
    # length, and cannot end before it starts.
    @board
    Scenario: Moving the start moves the end
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "start date" with "2027-07-09T20:00"
      And I fill in "end date" with "2027-07-09T23:00"
      And I fill in "start date" with "2027-07-16T20:30"
      Then the "end date" date field has value "2027-07-16T23:30"

    @board
    Scenario: Event appears in upcoming list
      Given I am logged in as a board member
      And there is an event "Listed Concert"
      And I navigate to the events page
      Then I see the text "Listed Concert"

    @board
    Scenario: Event has To confirm status by default
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "name" with "Fresh Gig"
      And I fill in "start date" with "2027-06-16T20:00"
      And I click the "Create event" button
      Then the event status badge shows "To confirm"

    @board
    Scenario: Board can confirm an event
      Given I am logged in as a board member
      And there is an unconfirmed event "Gig To Confirm"
      And I navigate to the events page
      When I open the event "Gig To Confirm"
      And I click the "Edit" link
      And I click the "Confirmed" button
      Then the "Confirmed" button is pressed
      When I leave the editor
      And I reload the page
      Then the event status badge shows "Confirmed"

    @board
    Scenario: Board confirms an event from its page
      Given I am logged in as a board member
      And there is an unconfirmed event "Gig Confirmed In Place"
      And I navigate to the events page
      When I open the event "Gig Confirmed In Place"
      And I set the event status to "Confirmed"
      Then the event status badge shows "Confirmed"
      When I reload the page
      Then the event status badge shows "Confirmed"

  Rule: Musicians set their own attendance

    Each musician can respond to an event with present, maybe, or absent.
    They can also choose an alternate instrument and leave a comment. The
    instrument shows once they come or may come. Both are rows, as at the top of
    the event: the comment waits behind an "Add a comment" row, since most
    answers have none, and a comment already left shows as a row that a tap
    edits.

    The answer shows as soon as it is tapped, before the server has it. If the
    server refuses it, the previous answer comes back and a message says so.

    @board
    Scenario: Set attendance to present
      Given I am logged in as a board member
      And there is an event "Presence Gig"
      And I navigate to the events page
      When I open the event "Presence Gig"
      And I choose "Present" as my answer
      Then the attendance summary counts 1 present

    @board
    Scenario: Primary instrument is pre-selected when responding
      Given I am logged in as a board member
      And there is an event "Instrument Gig"
      And I have answered "PRESENT" to "Instrument Gig"
      And I navigate to the events page
      When I open the event "Instrument Gig"
      Then the instrument selector shows my primary instrument

    @board
    Scenario: Choose a different instrument for an event
      Given I am logged in as a board member
      And there is an event "Alternate Instrument Gig"
      And I have answered "PRESENT" to "Alternate Instrument Gig"
      And I navigate to the events page
      When I open the event "Alternate Instrument Gig"
      And I select a different instrument in the instrument selector
      And I open the musician list
      And I choose the "Sections" view
      Then the musician list shows me in the selected instrument's section

    # Beside the event, on a wide screen, the list shows the instrument at once.
    @board
    Scenario: The list beside the event shows the instrument picked
      Given I am logged in as a board member
      And there is an event "Instrument Row Gig"
      And I have answered "PRESENT" to "Instrument Row Gig"
      And I navigate to the events page
      When I open the event "Instrument Row Gig"
      And I select a different instrument in the instrument selector
      Then the row of "Instrument Row Gig" in the list names the Trombone

    @board
    Scenario: Add a comment to attendance
      Given I am logged in as a board member
      And there is an event "Comment Gig"
      And I have answered "PRESENT" to "Comment Gig"
      And I navigate to the events page
      When I open the event "Comment Gig"
      And I leave the comment "Bringing my tuba"
      And I open the musician list
      Then I see the text "Bringing my tuba"

    @board
    Scenario: Change attendance to maybe
      Given I am logged in as a board member
      And there is an event "Maybe Gig"
      And I have answered "PRESENT" to "Maybe Gig"
      And I navigate to the events page
      When I open the event "Maybe Gig"
      And I choose "Maybe" as my answer
      Then the attendance summary counts 1 maybe

    @board
    Scenario: Change attendance to absent
      Given I am logged in as a board member
      And there is an event "Absent Gig"
      And I have answered "PRESENT" to "Absent Gig"
      And I navigate to the events page
      When I open the event "Absent Gig"
      And I choose "Absent" as my answer
      Then the attendance summary counts 1 absent

    @board
    Scenario: An answer shows before the server has it
      Given I am logged in as a board member
      And there is an event "Quick Answer Gig"
      And the server holds back answers
      And I navigate to the events page
      When I open the event "Quick Answer Gig"
      And I choose "Present" as my answer
      Then my answer is "Present" while the server has not answered
      When the server answers
      Then the attendance summary counts 1 present

    @board
    Scenario: An answer the server refuses goes back
      Given I am logged in as a board member
      And there is an event "Refused Answer Gig"
      And I have answered "MAYBE" to "Refused Answer Gig"
      And the server refuses answers
      And I navigate to the events page
      When I open the event "Refused Answer Gig"
      And I choose "Absent" as my answer
      Then my answer goes back to "Maybe"
      And I see the text "Failed to update participation"

    @board
    Scenario: An answer the server refuses is not sent again with the instrument
      Given I am logged in as a board member
      And there is an event "Refused Then Instrument Gig"
      And I have answered "PRESENT" to "Refused Then Instrument Gig"
      And the server refuses answers that keep the usual instrument
      And I navigate to the events page
      When I open the event "Refused Then Instrument Gig"
      And I choose "Maybe" as my answer
      And I select a different instrument in the instrument selector
      Then my answer goes back to "Present"
      When I reload the page
      Then my answer goes back to "Present"

    @board
    Scenario: A first answer the server refuses is not sent with the instrument
      Given I am logged in as a board member
      And there is an event "First Refused Gig"
      And the server refuses answers that keep the usual instrument
      And I navigate to the events page
      When I open the event "First Refused Gig"
      And I choose "Present" as my answer
      And I select a different instrument in the instrument selector
      Then my answer goes back to none
      When I reload the page
      Then my answer goes back to none

    @board
    Scenario: Two answers the server refuses leave the answer as it was
      Given I am logged in as a board member
      And there is an event "Twice Refused Gig"
      And the server refuses answers
      And I navigate to the events page
      When I open the event "Twice Refused Gig"
      And I choose "Present" as my answer
      And I choose "Maybe" as my answer
      Then my answer goes back to none

  Rule: The top of an event leads to the calendar and the map

    The date and the place are rows to tap, each with its action at the end:
    the date adds the event to the musician's calendar, the place opens
    directions to it.

    The kind of event shows under its name in the header, unless the event
    has no name of its own and is called by its kind. The first row gives the
    status, and whether the band's public calendar shows the event. Whoever
    runs the event changes the status from that row; the others only read it.

    @member
    Scenario: A member reads the status without changing it
      Given I am logged in as a member
      And there is an event "Status Read Gig"
      And I navigate to the events page
      When I open the event "Status Read Gig"
      Then the event status badge shows "Confirmed"
      And the event status cannot be changed

    @board
    Scenario: The date offers to add the event to my calendar
      Given I am logged in as a board member
      And there is an event "Calendar Gig"
      And I navigate to the events page
      When I open the event "Calendar Gig"
      Then I see the "Add to calendar" button

    @board
    Scenario: The place leads to directions
      Given I am logged in as a board member
      And there is an event "Yack Gig" at "Le Yack, Bègles"
      And I navigate to the events page
      When I open the event "Yack Gig"
      Then the event has a directions button to "Le Yack, Bègles"

  Rule: An event sums up who is coming and lists everyone on a page of its own

    The top of the event says who is coming, in a row under the organizers,
    before my own answer. A musician sees the faces and names of those who
    come; whoever runs the event reads how many are present, maybe, absent, or
    have not answered. For the board, a row above it counts each section;
    for whoever runs the event, a row under it counts the meals. Each row opens
    the list on its own view. The full list is one tap away, on a
    page of its own that the back button leaves. It shows the musicians by
    section, or by answer; grouped by answer, each row gives the instrument.
    Each view opens on a summary in its own terms, the answers or the
    sections, and a tap on a count leads to its group.
    An answer not given shows as an empty dashed circle, never as a button, to
    a musician who cannot change it.

    @board
    Scenario: The summary counts the answers
      Given I am logged in as a board member
      And there is an unanswered event "Summary Gig"
      And "Regular Member" has answered "PRESENT" to "Summary Gig"
      And I navigate to the events page
      When I open the event "Summary Gig"
      Then the attendance summary counts 1 present
      And the attendance summary counts 1 without answer

    @member
    Scenario: A musician sees who comes rather than the counts
      Given there is an event "Faces Gig"
      And "Existing User" has answered "PRESENT" to "Faces Gig"
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Faces Gig"
      Then who is coming names "Existing User"

    @member
    Scenario: A musician sees who is coming before giving their answer
      Given there is an event "Member Order Gig"
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Member Order Gig"
      Then who is coming shows before my answer

    @board
    Scenario: The musician list opens on its own page and back
      Given I am logged in as a board member
      And there is an event "List Gig"
      And I navigate to the events page
      When I open the event "List Gig"
      And I open the musician list
      Then I see the heading "Musicians"
      When I go back
      Then I see the heading "List Gig"

    @board
    Scenario: The musician list groups by answer
      Given I am logged in as a board member
      And there is an unanswered event "Answers Gig"
      And "Regular Member" has answered "MAYBE" to "Answers Gig"
      And I navigate to the events page
      When I open the event "Answers Gig"
      And I open the musician list
      And I choose the "Answers" view
      Then "Regular Member" is listed under "Maybe"
      And "Regular Member"'s row gives the instrument they play

    @board
    Scenario: The list sums up each answer and leads to its group
      Given I am logged in as a board member
      And there is an unanswered event "Summary Answers Gig"
      And "Regular Member" has answered "MAYBE" to "Summary Answers Gig"
      And I navigate to the events page
      When I open the event "Summary Answers Gig"
      And I open the musician list
      And I choose the "Answers" view
      And I pick "Maybe" in the summary of the list
      Then the "Maybe" group of the list is in view

  Rule: The musician list goes on to the next event's list

    From the musician list, the swipe leads to the list of the next or
    previous event, like on the event itself, so the board can go through the
    answers event by event. The arrow keys do too, unless the focus is on the
    choice of view, which they move along. The list keeps its view, and its header
    gives the day of the event, so two lists that look the same are not mixed up.

    @board
    Scenario: The musician list goes on to the next event, on the same view
      Given there is an event "Monday Rehearsal" in band A in 3 days
      And there is an event "Tuesday Rehearsal" in band A in 4 days
      And I am logged in as a board member
      And I navigate to the events page
      When I open the event "Monday Rehearsal"
      And I open the musician list
      And I choose the "Answers" view
      And I swipe to the next event
      Then I see the musician list of "Tuesday Rehearsal"
      And the "Answers" view is chosen
      And the header gives the day of "Tuesday Rehearsal"
      When I swipe to the previous event
      Then I see the musician list of "Monday Rehearsal"

  Rule: The agenda is one list, from the past to the future

    The list opens on today. The events not over yet fill the screen, and the
    Today mark sits just above it. A few past events are already loaded above
    the mark, so a swipe down scrolls instead of reloading the page. Scrolling
    up loads older events, 20 at a time, without a jump in the list. An event
    going on shows once, below the mark, and its musicians can still answer
    it. A timed event without an end is taken to last a day.

    While the first event not over is off screen, a floating Today button
    shows when the reader scrolls back toward it, or reaches an end of the
    list. It hides while the reader scrolls away from today, and while the
    list scrolls back to today. The Today mark, and the Agenda tab even when it is the current
    one, go back to today too. Going back to today sets the agenda as it
    opens: the older and later events loaded meanwhile go, and so do those
    still on their way. For the keyboard,
    a "Load older events" button shows when it has the focus.

    Going back from an event or a group comes back to the same place in the
    list, with the back arrow as with the phone's back, and its row lights up
    for a moment. A
    link from an older version of the app may ask for the past events: the
    list still opens on today.

    Opened on an event, from a link or from another page, the list opens on
    today when the event shows there. Otherwise it loads the events up to
    that one, however far it is from today, and shows it selected in the
    middle of the screen. Going back to today drops the events loaded for
    it.

    @board
    Scenario: The list opens on the events not over yet
      Given there is an event "Last Week's Gig" 7 days ago
      And there is an event "Filtered Concert"
      And I am logged in as a board member
      When I navigate to the events page
      Then the first event on screen is "Filtered Concert"
      And the Today mark is just above the screen
      When I scroll the list up
      Then I see the Today mark
      And I see the text "Last Week's Gig"

    @board
    Scenario: An event going on shows once, below the Today mark, and is still open to answers
      Given there is an event "Last Week's Gig" 7 days ago
      And there is an event "Street Parade" that started an hour ago and ends in two hours
      And I am logged in as a board member
      When I navigate to the events page
      Then the first event on screen is "Street Parade"
      And the event "Street Parade" is marked as going on
      And the event "Street Parade" shows once
      When I cycle my attendance on "Street Parade"
      Then my attendance on "Street Parade" is "PRESENT"
      When I reload the page
      Then my attendance on "Street Parade" is "PRESENT"

    @board
    Scenario: An all-day event going on shows below the Today mark
      Given there is an all-day event "Village Fair" from yesterday to tomorrow
      And I am logged in as a board member
      When I navigate to the events page
      Then the first event on screen is "Village Fair"
      And the event "Village Fair" is marked as going on
      And the event "Village Fair" shows once

    @board
    Scenario: On a phone, the back arrow of an event comes back to the same place in the list
      Given the window is compact
      And there are 30 events in the past
      And I am logged in as a board member
      And I navigate to the events page
      When I scroll the list up by two screens
      And I note the first event on screen
      And I open the event I noted
      And I click the back arrow
      Then the first event on screen is the one I noted
      And the event I noted lights up

    @board
    Scenario: On a phone, the bar over the agenda stays flat while it shows today
      Given the window is compact
      And there are 30 events in the past
      And I am logged in as a board member
      When I navigate to the events page
      Then the agenda opens on today with the top app bar flat
      When I scroll the list up by two screens
      Then the top app bar is lifted

    @board
    Scenario: On a phone, the bar over the agenda of all my bands stays flat while it shows today
      Given the window is compact
      And there are 30 events in the past
      And I am logged in as a board member
      When I navigate to the all-bands events page
      Then the agenda opens on today with the top app bar flat
      When I scroll the list up by two screens
      Then the top app bar is lifted

    @board
    Scenario: Scrolling up loads older events
      Given there are 30 events in the past
      And I am logged in as a board member
      When I navigate to the events page
      And I scroll the list up to its start
      Then I see the 30 past events, oldest first
      And I am at the start of the agenda

    @board
    Scenario: The start of the list goes back to today
      Given there are 30 events in the past
      And there is an event "Filtered Concert"
      And I am logged in as a board member
      And I navigate to the events page
      When I scroll the list up to its start
      Then I am at the start of the agenda
      And I see the floating Today button
      When I click the floating Today button
      Then the first event on screen is "Filtered Concert"
      And only the first few past events are loaded

    @board
    Scenario: The end of the list goes back to today
      Given there are 15 upcoming events
      And I am logged in as a board member
      And I navigate to the events page
      When I scroll the list down to its end
      Then I am at the end of the agenda
      And I see the floating Today button
      When I click the floating Today button
      Then the Today mark is just above the screen

    @board
    Scenario: The floating Today button shows on the way back to today
      Given there are 60 events in the past
      And there is an event "Filtered Concert"
      And I am logged in as a board member
      And I navigate to the events page
      Then I do not see the floating Today button
      When I scroll the list up by two screens
      Then I do not see the floating Today button
      When I scroll the list down a little
      Then I see the floating Today button
      When I scroll the list up
      Then I do not see the floating Today button
      When I scroll the list down a little
      And I click the floating Today button
      Then the first event on screen is "Filtered Concert"
      And I do not see the floating Today button
      And only the first few past events are loaded

    @board
    Scenario: The Today mark goes back to today
      Given there are 30 events in the past
      And there is an event "Filtered Concert"
      And I am logged in as a board member
      And I navigate to the events page
      When I scroll the list up by two screens
      And I click the Today mark
      Then the first event on screen is "Filtered Concert"
      And only the first few past events are loaded

    @board
    Scenario: The Today mark leaves out the older events still on their way
      Given there are 30 events in the past
      And there is an event "Filtered Concert"
      And older events are slow to come
      And I am logged in as a board member
      And I navigate to the events page
      When I scroll the list up until older events are asked for
      And I click the Today mark
      And the older events on their way arrive
      Then the first event on screen is "Filtered Concert"
      And only the first few past events are loaded

    @board
    Scenario: The keyboard loads older events with a button
      Given there are 30 events in the past
      And I am logged in as a board member
      And I navigate to the events page
      When I tab to the "Load older events" button
      Then I see the "Load older events" button
      When I press "Enter"
      Then more past events show

    @board
    Scenario: Going back from an event comes back to the same place
      Given the window is compact
      And there are 30 events in the past
      And I am logged in as a board member
      And I navigate to the events page
      When I scroll the list up to its start
      And I open the first event of the list
      And I go back
      Then I am at the start of the agenda

    @board
    Scenario: Tapping the Agenda tab comes back to today
      Given the window is compact
      And there are 30 events in the past
      And there is an event "Filtered Concert"
      And I am logged in as a board member
      And I navigate to the events page
      When I scroll the list up to its start
      And I tap the Agenda tab
      Then the first event on screen is "Filtered Concert"

    @board
    Scenario: A link to the past events opens on today
      Given there is an event "Last Week's Gig" 7 days ago
      And there is an event "Filtered Concert"
      And I am logged in as a board member
      When I follow a link to the past events
      Then the first event on screen is "Filtered Concert"

    @board
    Scenario: An event that shows at today opens the agenda on today
      Given the window is expanded
      And there are 30 events in the past
      And there is an event "Filtered Concert"
      And I am logged in as a board member
      When I follow a link to the event "Filtered Concert"
      Then the first event on screen is "Filtered Concert"
      And the Today mark is just above the screen

    @board
    Scenario: An event far from today shows selected in the agenda
      Given the window is expanded
      And there are 30 events in the past
      And there is an event "Filtered Concert"
      And I am logged in as a board member
      When I follow a link to the event "Old gig 25"
      Then the agenda shows the event "Old gig 25" selected
      When I tap the Agenda tab
      And I tap the Agenda tab
      Then the first event on screen is "Filtered Concert"
      And the agenda does not hold the event "Old gig 25"

    @board
    Scenario: Back to an event far from today shows it in the agenda again
      Given the window is expanded
      And there are 30 events in the past
      And there is an event "Filtered Concert"
      And I am logged in as a board member
      When I follow a link to the event "Old gig 25"
      And I tap the Agenda tab
      And I tap the Agenda tab
      And the agenda does not hold the event "Old gig 25"
      And I go back
      Then the agenda shows the event "Old gig 25" selected

  Rule: Board members edit, filter, and delete events

    @board
    Scenario: Edit an event
      Given I am logged in as a board member
      And there is an event "Concert To Rename"
      And I navigate to the events page
      When I open the event "Concert To Rename"
      And I click the "Edit" link
      Then I see the heading "Edit event"
      And the "name" field has value "Concert To Rename"
      When I fill in "name" with "Renamed Concert"
      And I leave the editor
      Then I see the text "Renamed Concert"

    @board
    Scenario: Board can reset event to pending
      Given I am logged in as a board member
      And there is an event "Gig To Unconfirm"
      And I navigate to the events page
      When I open the event "Gig To Unconfirm"
      And I click the "Edit" link
      And I click the "To confirm" button
      Then the "To confirm" button is pressed
      When I leave the editor
      And I reload the page
      Then the event status badge shows "To confirm"

    @board
    Scenario: Delete an event
      Given I am logged in as a board member
      And there is an event "Concert To Delete"
      And I navigate to the events page
      When I open the event "Concert To Delete"
      And I click the "Edit" link
      And I click the "Delete event" button
      And I confirm the dialog
      Then I am on the "events" page
      And I do not see the text "Concert To Delete"

    @board
    Scenario: Filter events by confirmation status
      Given I am logged in as a board member
      And I navigate to the events page
      Then I see the filters showing "To confirm, Confirmed"
      When I open the filters
      And I toggle the "Cancelled" checkbox
      Then the filters show "To confirm, Confirmed, Cancelled"

    @board
    Scenario: Filter events by event type
      Given I am logged in as a board member
      And I navigate to the events page
      When I open the filters
      Then I see checkboxes for each event type

    @board
    Scenario: Filters persist when switching between list and matrix views
      Given I am logged in as a board member
      And I navigate to the events page
      When I open the filters
      And I toggle the "Cancelled" checkbox
      And I switch to the table view
      Then the status filter includes "Cancelled" in the URL
      When I switch to the list view
      Then the status filter includes "Cancelled" in the URL

    @board
    Scenario: New filters keep the rows shown while the list loads
      Given there is an event "Lone Rehearsal"
      And there is a busking event "Street Busking" in 7 days
      And I am logged in as a board member
      And I navigate to the events page
      And the server holds back the event lists
      When I open the filters
      And I toggle the "Rehearsal" checkbox
      Then the list shows "Street Busking" and not "Lone Rehearsal" while the server has not answered
      When the server answers
      Then the list shows "Street Busking" and not "Lone Rehearsal"

  Rule: Each band keeps its event filters on the device

    The status and type filters picked for a band hold from one visit to the
    next, on the same device. A link that carries filters of its own shows
    them for that visit and leaves the kept ones alone. Resetting brings back
    the defaults. When the filters leave the list or the table empty, it says
    the filters may be the reason and offers to reset them. Only a filter that
    leaves out a default status or a type counts: ticking Cancelled shows more.
    When the filters empty only one side of today, the Today mark stays, and
    that side says it is empty.

    @board
    Scenario: A band's filters hold on the next visit
      Given I am logged in as a board member
      And I navigate to the events page
      When I open the filters
      And I toggle the "Cancelled" checkbox
      And I come back to the events page later
      And I open the filters
      Then the filters show "To confirm, Confirmed, Cancelled"

    @board
    Scenario: Filters picked on the table hold on the list
      Given I am logged in as a board member
      And I navigate to the events page
      When I switch to the table view
      And I open the filters
      And I toggle the "Cancelled" checkbox
      And I switch to the list view
      And I open the filters
      Then the filters show "To confirm, Confirmed, Cancelled"

    @board
    Scenario: A link with its own filters leaves the kept ones alone
      Given I am logged in as a board member
      And I navigate to the events page
      When I open the filters
      And I toggle the "Cancelled" checkbox
      And I follow a link to the confirmed events only
      And I open the filters
      Then the "Cancelled" checkbox is not checked
      When I come back to the events page later
      And I open the filters
      Then the filters show "To confirm, Confirmed, Cancelled"

    @board
    Scenario: Resetting the filters brings back the defaults
      Given I am logged in as a board member
      And I navigate to the events page
      When I open the filters
      And I toggle the "Cancelled" checkbox
      And I click the "Reset filters" button
      And I come back to the events page later
      And I open the filters
      Then the filters show "To confirm, Confirmed"
      And the "Cancelled" checkbox is not checked

    @board
    Scenario: The list offers to reset filters that hide every event
      Given there is an event "Lone Rehearsal"
      And I am logged in as a board member
      And I navigate to the events page
      When I open the filters
      And I toggle the "Rehearsal" checkbox
      And I close the filters
      Then I see the text "No events match the filters."
      And I do not see the text "Lone Rehearsal"
      When I click the "Reset filters" button
      Then I see the text "Lone Rehearsal"
      And I do not see the text "No events match the filters."

    @board
    Scenario: Filters that empty the future keep the past and the Today mark
      Given there is an event "Lone Rehearsal"
      And there is a busking event "Last Week's Busking" 7 days ago
      And I am logged in as a board member
      And I navigate to the events page
      When I open the filters
      And I toggle the "Rehearsal" checkbox
      And I close the filters
      Then I see the text "No upcoming events match the filters."
      When I scroll the list up
      Then I see the Today mark
      And I see the text "Last Week's Busking"

    @board
    Scenario: The table offers to reset filters that hide every event
      Given there is an event "Lone Rehearsal"
      And I am logged in as a board member
      And I navigate to the events page
      When I switch to the table view
      And I open the filters
      And I toggle the "Rehearsal" checkbox
      And I close the filters
      Then I see the text "No events match the filters."
      When I click the "Reset filters" button
      Then I see the text "Lone Rehearsal"
      And I do not see the text "No events match the filters."

    @board
    Scenario: Showing cancelled events does not blame the filters
      Given I am logged in as a board member
      And I navigate to the events page
      When I open the filters
      And I toggle the "Cancelled" checkbox
      And I close the filters
      Then I see the text "No events."
      And I do not see the text "match the filters"

  Rule: Events from all bands are browsable together

    The all-bands view aggregates every band's events and offers the same
    status and type filters as a single band, mirrored to the URL.
    Its attendance table can't span bands, so it first asks which one to open.

    @board
    Scenario: The all-bands events view offers the same filters
      Given I am logged in as a board member
      And I navigate to the all-bands events page
      Then I see the filters showing "To confirm, Confirmed"
      When I open the filters
      Then I see checkboxes for each event type

    @board
    Scenario: The all-bands table view opens a band's matrix via a picker
      Given I am logged in as a board member
      And I navigate to the all-bands events page
      When I open the table view band picker
      Then I see the text "Choose a band"
      When I choose the band "Test Fanfare" from the band picker
      Then I am on the "attendance matrix" page

  Rule: Events open in a master-detail layout with quick attendance

    The events list opens directly in a master-detail layout, and musicians can
    cycle their attendance straight from the list.

    @board
    Scenario: Events open in a master-detail layout
      Given I am logged in as a board member
      And there is an event "Detail Pane Gig"
      And I navigate to the events page
      Then I see the text "Select an event to see its details"

    @board
    Scenario: Cycle attendance from the list
      Given I am logged in as a board member
      And there is an event "E2E List Cycle Event"
      And I navigate to the events page
      Then my attendance on "E2E List Cycle Event" is "NOT_ANSWERED"
      When I cycle my attendance on "E2E List Cycle Event"
      Then my attendance on "E2E List Cycle Event" is "PRESENT"
      When I cycle my attendance on "E2E List Cycle Event"
      Then my attendance on "E2E List Cycle Event" is "MAYBE"
      When I cycle my attendance on "E2E List Cycle Event"
      Then my attendance on "E2E List Cycle Event" is "ABSENT"
      When I cycle my attendance on "E2E List Cycle Event"
      Then my attendance on "E2E List Cycle Event" is "PRESENT"
      When I reload the page
      Then my attendance on "E2E List Cycle Event" is "PRESENT"

  Rule: The arrows and the swipe follow the list shown

    From an event, the next and previous ones are those of the list beside it:
    in its order, with its filters, and in the all-bands view whatever their
    band. The arrow keys move like the swipe.

    @board
    Scenario: The all-bands view goes on to the next band's event
      Given there is an event "Morning Parade" in band A in 3 days
      And there is an event "Noon Parade" in band B in 4 days
      And there is an event "Evening Parade" in band A in 5 days
      And I am logged in as a board member
      And I navigate to the all-bands events page
      When I open the event "Morning Parade"
      And I go to the next one
      Then I see the heading "Noon Parade"
      When I go to the next one
      Then I see the heading "Evening Parade"
      When I go to the previous one
      Then I see the heading "Noon Parade"

    @board
    Scenario: From a past event, the next one is later, across today
      Given there is an event "Older Gig" 14 days ago
      And there is an event "Last Week's Gig" 7 days ago
      And there is an event "Filtered Concert"
      And I am logged in as a board member
      And I navigate to the events page
      When I scroll the list up
      And I open the event "Older Gig"
      And I go to the next one
      Then I see the heading "Last Week's Gig"
      When I go to the next one
      Then I see the heading "Filtered Concert"

  Rule: Regular members have limited event access

    Members can view events but cannot create or manage them.

    @member
    Scenario: Member cannot see New event button
      Given I am logged in as a member
      And I navigate to the events page
      Then I see the heading "Events"
      And I do not see the "New event" link

    @member
    Scenario: Member reads everyone's answers but cannot change them
      Given there is an event "Season Opener"
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Season Opener"
      And I open the musician list
      Then I see the text "Existing User"
      And I cannot change anyone's answer

  Rule: Long notes fold under a button

    Notes longer than a few lines stop with a fade and a "Show more" button,
    so they do not push the rest of the event down. A tap on their title folds
    and unfolds them too. Short notes show whole.
    The notes and the attached files sit under my answer, in an "Infos"
    section.
    The private notes say who reads them. Notes unfolded on a device stay
    unfolded there for that event, until their text changes.

    @member
    Scenario: Long notes open on demand
      Given there is an event "Long Notes Gig" with notes of 20 lines
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Long Notes Gig"
      Then the notes are folded
      When I unfold the notes
      Then the notes are unfolded
      When I reload the page
      Then the notes are unfolded

    @member
    Scenario: The title of long notes folds and unfolds them
      Given there is an event "Long Notes Gig" with notes of 20 lines
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Long Notes Gig"
      And I tap the title of the notes
      Then the notes are unfolded
      When I tap the title of the notes
      Then the notes are folded

  Rule: Private notes reach only the board and the event's organizers

    An event carries a second set of notes for whoever runs it — the venue
    contact, access details. The rest of the band never receives them: the API
    withholds the field rather than leaving the page to hide it.

    @board
    Scenario: Board member writes a private note and reads it back
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "name" with "Gig With A Contact"
      And I fill in "start date" with "2027-09-12T20:00"
      And I fill in "Private notes" with "Venue contact: Marie"
      And I click the "Create event" button
      Then I am on the "event" page
      And I see the text "Venue contact: Marie"

    @member
    Scenario: Member does not see the private note
      Given there is an event "Gig With A Private Note" with the private note "Backstage code 1234"
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Gig With A Private Note"
      Then I see the heading "Gig With A Private Note"
      And I do not see the text "Backstage code 1234"

  Rule: Board members attach files to events

    Files can be attached while creating an event or later from its edit page,
    where they are also removed. Reordering attachments is drag-and-drop, covered
    by the backend tests (test_routers_events) rather than here.

    @board
    Scenario: Attach a file when creating an event
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "name" with "Gig With Poster"
      And I fill in "start date" with "2027-07-15T20:00"
      And I attach the event file "poster.png"
      And I click the "Create event" button
      Then I am on the "event" page
      And I see the "poster.png" button

    @board
    Scenario: Add and remove an attachment from the edit page
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "name" with "Gig To Enrich"
      And I fill in "start date" with "2027-07-16T20:00"
      And I click the "Create event" button
      Then I am on the "event" page
      When I click the "Edit" link
      And I attach the event file "contract.pdf"
      Then I see the text "contract.pdf"
      When I remove the event attachment "contract.pdf"
      Then I do not see the text "contract.pdf"

  Rule: Pictures and PDFs attached to an event open in a viewer, one after the other

    The tiles show no file name: the picture or the first page says what the
    file is. A file shown as an icon keeps its name. A recording stays out of
    the viewer and goes to the device, as before. The viewer zooms like the
    sheet-music reader, whose scenarios cover the zoom.

    Background:
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "name" with "Gig With Files"
      And I fill in "start date" with "2027-07-17T20:00"
      And I attach the event files "poster.png, contract.pdf, rehearsal.mp3"
      And I click the "Create event" button
      Then I am on the "event" page

    @board
    Scenario: A recording on its way to the device waits
      Given the server holds back recordings
      When I open the file "rehearsal.mp3"
      Then the "rehearsal.mp3" button waits for the server
      When the server answers
      Then the "rehearsal.mp3" button no longer waits for the server

    @board
    Scenario: A picture opens in the viewer
      When I open the file "poster.png"
      Then the viewer shows the picture "poster.png"
      And the viewer is at "1 of 2"

    @board
    Scenario: The viewer goes on to the PDF
      When I open the file "poster.png"
      And I go to the next file in the viewer
      Then the viewer shows the pages of the PDF
      And the viewer is at "2 of 2"

    @board
    Scenario: Back closes the viewer
      When I open the file "contract.pdf"
      And I go back
      Then the viewer is closed
      And I am on the "event" page
