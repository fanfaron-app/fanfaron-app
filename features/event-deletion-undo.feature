Feature: Restoring a deleted event

  The board can restore an event it deleted, for 7 days. The event is then
  erased for good.

  Background:
    Given there is an event "Spring Concert"

  Rule: A deleted event leaves the band

    Nobody finds it in the agenda, the table, the calendar feeds, the public
    calendar, the activity feed, the clashes, the setlists or the band's
    export. For anyone off the board, its organizers included, its links lead
    to the same page as an event that does not exist. The backend tests check
    every route that reads the app (test_deleted_events).

    Its claims stay, as claims with no event dated on the event's day. Its
    files no longer count in the band's storage. A group left with no other
    event no longer shows.

    Before the deletion, the app says until which day the board can restore
    the event.

    @board
    Scenario: The board is told until when it can restore the event
      Given today is March 1
      And I am logged in as a board member
      When I start deleting the event "Spring Concert"
      Then I am told that the board can restore it until "March 8"

    @member
    Scenario: A musician no longer finds a deleted event
      Given there is an event "Summer Concert"
      And the board deleted the event "Spring Concert"
      And I am logged in as a member
      When I navigate to the events page
      Then I see the text "Summer Concert"
      And I do not see the text "Spring Concert"
      And the filters do not offer the deleted events

    @member
    Scenario: A link to a deleted event leads a musician to the agenda
      Given the board deleted the event "Spring Concert"
      And I am logged in as a member
      When I follow a link to the event "Spring Concert"
      Then I am on the "events" page
      And I do not see the text "Spring Concert"

  Rule: The board finds the deleted events in the agenda

    "Deleted" is one of the statuses in the filters, for the board only. It is
    off by default. A deleted event then shows on its day, marked as deleted,
    with no answer to give. In the view of all bands, the filter shows the
    deleted events of the bands whose board I am on. The table never shows
    them.

    The page of a deleted event gives its details and the answers, to read
    only. It says which status the event had, and when it will be erased.

    @board
    Scenario: The deleted events show once the filters ask for them
      Given there is an event "Summer Concert"
      And the board deleted the event "Spring Concert"
      And I am logged in as a board member
      And I navigate to the events page
      Then I see the text "Summer Concert"
      And I do not see the text "Spring Concert"
      When I show the deleted events too
      Then the row of "Spring Concert" in the list says "Deleted"
      And the row of "Spring Concert" asks for no answer

    @board
    Scenario: The page of a deleted event says what will become of it
      Given today is March 1
      And the board deleted the event "Spring Concert"
      And I am logged in as a board member
      When I follow a link to the event "Spring Concert"
      Then the event status badge shows "Deleted"
      And the event status badge shows "Was confirmed"
      And the event status badge shows "erased on March 8"
      And I cannot answer, edit or share the event

  Rule: The board restores an event as it was

    The event comes back with its status, answers, organizers, setlists, files
    and links. It goes back to its group and its claims go back to it. Any
    board member can restore it, in one tap.

    @board
    Scenario: Delete an event, then restore it
      Given I have answered "PRESENT" to "Spring Concert"
      And I am logged in as a board member
      When I start deleting the event "Spring Concert"
      And I confirm the dialog
      Then I am on the "events" page
      When I show the deleted events too
      And I open the event "Spring Concert"
      And I restore the event
      Then the event status badge shows "Confirmed"
      And my answer to the event is "Present"

    @board
    Scenario: A restored event gets its claims and its group back
      Given the event "Spring Concert" has a claim "Van rental"
      And the event "Spring Concert" is the only one of the group "Dunkirk carnival"
      And the board deleted the event "Spring Concert"
      And I am logged in as a board member
      When I follow a link to the event "Spring Concert"
      Then the event is part of no group
      When I restore the event
      Then the event is part of the group "Dunkirk carnival"
      When I open the claims of the event "Spring Concert"
      Then I see the text "Van rental"

  Rule: The band hears of a deletion, then of a restoration

    A deletion waits 30 seconds before it reaches the band, as the other
    changes that can be undone. It reaches the musicians who answered present
    and the board. An event restored in the meantime reaches nobody.

    An event restored later reaches the people who heard of its deletion.
    Whoever restores it is not told. Nobody hears of an event already over, nor
    of a cancelled event restored. A status changed just before the deletion is
    told once the event is back.
    The notification belongs to the same category as a deletion, and opens the
    event. The notifications are covered by the backend tests
    (test_deleted_events, test_services_notifications).

  Rule: A deleted event is erased after 7 days

    The board can restore the event until the end of the last day announced. A
    nightly job then erases it for good, with its answers and its files. Its
    group goes too when no other event is left in it, deleted or not. Its
    claims stay, with no event. Nobody is told. The job is covered by the
    backend tests (test_deleted_events).
