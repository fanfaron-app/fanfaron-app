Feature: Draft events

  The board prepares an event as a draft, which only the board sees. The band
  hears of it once it is published. See also
  features/event-deletion-undo.feature.

  Rule: The board creates an event as a draft

    The new event form starts with a "Draft" switch, off by default. Only the
    board creates events, so only the board creates drafts. Creating or
    editing a draft notifies nobody. The backend tests cover it
    (test_draft_events).

    @board
    Scenario: Create a draft
      Given I am logged in as a board member
      And I navigate to the new event page
      When I turn on "Draft"
      And I fill in "Name" with "Spring Concert"
      And I fill in "start date" with "2027-06-15T20:00"
      And I click the "Save the draft" button
      Then the event status badge shows "Draft"
      And the event status badge shows "only the board sees it"

    @board
    Scenario: A new event is not a draft unless the board says so
      Given I am logged in as a board member
      When I navigate to the new event page
      Then the "Draft" switch is off

  Rule: Only the board sees a draft

    A draft shows nowhere else: not in the agenda or the table of the
    musicians, the calendar feeds, the public calendar, the activity feed, the
    clashes, nor in the events of a setlist or a group. A group with only
    drafts shows to the board only. For anyone off the board, the links of a
    draft lead to the same page as an event that does not exist. The backend
    tests check every route that reads the app (test_draft_events).

    The organizers off the board do not see the draft either, even when they
    are named on it. They find the event once it is published.

    The calendar feeds leave the drafts out for the board too: a calendar can
    be shared, and the app cannot tell who reads it. The band's export, made
    for the board, holds the drafts and says that they are drafts.

    @member
    Scenario: A musician does not see a draft
      Given there is a draft "Spring Concert"
      And I am logged in as a member
      And there is an event "Summer Concert"
      When I navigate to the events page
      Then I see the text "Summer Concert"
      And I do not see the text "Spring Concert"
      And the filters do not offer the drafts

    @member
    Scenario: A link to a draft leads a musician to the agenda
      Given there is a draft "Spring Concert"
      And I am logged in as a member
      When I follow a link to the event "Spring Concert"
      Then I am on the "events" page
      And I do not see the text "Spring Concert"

    @member
    Scenario: An organizer off the board does not see the draft
      Given there is a draft "Spring Concert"
      And "Regular Member" organizes the event "Spring Concert"
      And there is an event "Summer Concert"
      And I am logged in as a member
      When I navigate to the events page
      Then I see the text "Summer Concert"
      And I do not see the text "Spring Concert"

  Rule: The board finds the drafts in the agenda

    A draft shows on its day, marked as a draft. "Draft" is one of the
    statuses in the filters, for the board only. It is on by default. The
    attendance table leaves the drafts out, as nobody answers them.

    @board
    Scenario: The agenda shows the drafts to the board
      Given there is a draft "Spring Concert"
      And I am logged in as a board member
      When I navigate to the events page
      Then the row of "Spring Concert" in the list says "Draft"
      And the row of "Spring Concert" asks for no answer

    @board
    Scenario: The board hides the drafts
      Given there is a draft "Spring Concert"
      And there is an event "Summer Concert"
      And I am logged in as a board member
      And I navigate to the events page
      When I hide the drafts
      Then I see the text "Summer Concert"
      And I do not see the text "Spring Concert"

  Rule: Nobody answers a draft

    A draft takes no answer and no claim, even from the board. Its page shows
    neither the answers nor the sections, and it cannot be shared.

    @board
    Scenario: The board cannot answer a draft
      Given there is a draft "Spring Concert"
      And I am logged in as a board member
      When I follow a link to the event "Spring Concert"
      Then the event status badge shows "Draft"
      And I cannot answer or share the event

  Rule: The board publishes a draft

    A draft is either to confirm or confirmed. Its page says which one, and the
    board changes it on the edit page. The event is published with that status.
    A draft cannot be cancelled: the board deletes it.

    Publishing asks first, because the band is notified. The band then hears of
    the event as of any new event, once, even when it is confirmed. An event
    already over is published without notifying anyone. The notifications are covered
    by the backend tests (test_draft_events).

    A published event never goes back to a draft. The board cancels it or
    deletes it instead.

    @board
    Scenario: Publish a draft
      Given there is a confirmed draft "Spring Concert"
      And I am logged in as a board member
      When I follow a link to the event "Spring Concert"
      And I publish the event
      Then I am told that the musicians will be notified
      When I confirm the dialog
      Then the event status badge shows "Confirmed"
      And I can answer the event

    @board
    Scenario: A draft cannot be cancelled
      Given there is a draft "Spring Concert"
      And I am logged in as a board member
      When I open the edit page of the event "Spring Concert"
      Then the statuses offered are "To confirm" and "Confirmed"

  Rule: The board deletes a draft

    A deleted draft can be restored as any event, and comes back as a draft.
    Nobody is notified of either (test_draft_events).

    @board
    Scenario: A restored draft is still a draft
      Given there is a draft "Spring Concert"
      And the board deleted the event "Spring Concert"
      And I am logged in as a board member
      When I follow a link to the event "Spring Concert"
      And I restore the event
      Then the event status badge shows "Draft"
