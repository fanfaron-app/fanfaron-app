Feature: Event groups

  A festival, a carnival weekend or a tour is several events: each has its
  own time, place, setlist and answers. A group ties them together under one
  name, so the agenda shows them as a whole and a musician answers them in
  one go.

  A group is not an event. It has no answers, no playability and no dates of
  its own: its dates run from its first event to its last. Everything that
  works on events (answers, playability, conflicts, the table view, the
  calendar feeds) keeps working on each event as before. An app that does not
  know about groups shows the events one by one.

  A group belongs to one band. The board makes and edits groups; every
  musician sees them. On screen, the word always comes with what it holds
  ("Group of events", "Part of the group Carnival"), so that it is not taken
  for the band.

  # First lot. Later lots, on request: answer for every event of a group from
  # its page or after answering one of them, shared notes and files, a table of the group's musicians, one
  # notification per group, copying a group to next year.

  Rule: The board puts events in a group

    The event form has a "Group of events" field: none, one of the band's
    groups, or a new group, which asks only for a name. The new group is made
    when the event is saved, so giving up a new event leaves no empty group
    behind. A group may hold a single event, so the board can make the group
    before the other events. A group left with no event is deleted.

    The field lists first the groups with an event not over yet, the closest
    first, then the past ones, the latest first. Each says its dates. When
    the band has many groups, a search box finds one by its name.

    @board
    Scenario: Make a group from an event
      Given I am logged in as a board member
      And there is an event "Morning parade"
      And I navigate to the events page
      When I open the event "Morning parade"
      And I click the "Edit" link
      And I choose "New group…" in the group field
      And I fill in "Group name" with "Dunkirk carnival"
      And I click the "Create the group" button
      And I leave the editor
      Then the event is part of the group "Dunkirk carnival"

    @board
    Scenario: Add an event to a group
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And there is an event "Evening concert"
      And I navigate to the events page
      When I open the event "Evening concert"
      And I click the "Edit" link
      And I choose "Dunkirk carnival" in the group field
      And I leave the editor
      Then the event is part of the group "Dunkirk carnival"

    @board
    Scenario: Make a new event in a new group
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "name" with "Opening parade"
      And I fill in "start date" with "2027-06-15T10:00"
      And I choose "New group…" in the group field
      And I fill in "Group name" with "Riverside festival"
      And I click the "Create the group" button
      And I click the "Create event" button
      Then the event is part of the group "Riverside festival"

    @board
    Scenario: Take an event out of its group
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And I navigate to the events page
      When I open the event "Evening concert"
      And I click the "Edit" link
      And I choose "None" in the group field
      And I leave the editor
      Then the event is part of no group
      And there is a group "Dunkirk carnival"

    @board
    Scenario: A group left with no event is deleted
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I navigate to the events page
      When I open the event "Morning parade"
      And I click the "Edit" link
      And I choose "None" in the group field
      And I leave the editor
      Then there is no group "Dunkirk carnival"

    @board
    Scenario: Find a past group
      Given I am logged in as a board member
      And there are 12 past groups, among them "Dunkirk carnival 2019"
      And there is an event "Forgotten serenade" 7 days ago
      And I navigate to the events page
      When I open the event "Forgotten serenade"
      And I click the "Edit" link
      And I search the group field for "2019"
      And I choose "Dunkirk carnival 2019" in the group field
      And I leave the editor
      Then the event is part of the group "Dunkirk carnival 2019"

    @member
    Scenario: A musician sees the group of an event but cannot change it
      Given I am logged in as a member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I navigate to the events page
      When I open the event "Morning parade"
      Then the event is part of the group "Dunkirk carnival"
      And I do not see the "Edit" link

  Rule: The agenda shows a group as one block

    A group shows at the place of its first event, with its name, how many
    events it holds and my answers to them: in words, and as a ring around
    its chevron with one arc per event, in the colours of the answers. Its
    events come below. An event of another band or outside the group that falls
    between them shows after the block. The block opens unfolded while one of
    its events waits for my answer, and folded otherwise; what I fold or unfold
    stays so until the page reloads. On a wide screen, a group I folded
    unfolds when one of its events opens beside the list. The ring folds and unfolds it, and the
    heading leads to the group's page. Its events show a size below its name.
    A group that holds a single event shows as a plain event.

    A group with an event not over yet shows below the Today mark, as an
    event going on does, with its events already over inside it. The list
    never cuts a group: a page that reaches a group holds all its events.

    In the list of all my bands, an event of a group that clashes with an
    event of another band stays in its group. The clash shows under it, and
    under the other event, as a clash with an event not beside it does.

    Out of its group, an event is named after it: "Brittany tour · Vannes".
    So it is in a clash, a notification, the activity, a claim, the next
    events of the home page and a calendar feed. Within the
    group, in the agenda, the group's page and the table, its own name is
    enough.

    @board
    Scenario: A group waiting for my answer shows unfolded
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And I have answered "PRESENT" to "Morning parade"
      When I navigate to the events page
      Then I see the group "Dunkirk carnival" with 2 events
      And I see the event "Evening concert" in the group "Dunkirk carnival"

    @board
    Scenario: A group I answered in full shows folded
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And I have answered "PRESENT" to "Morning parade"
      And I have answered "ABSENT" to "Evening concert"
      When I navigate to the events page
      Then I see the group "Dunkirk carnival" with 2 events
      And the group "Dunkirk carnival" says "1 present · 1 absent"
      And I do not see the event "Evening concert" in the agenda
      When I unfold the group "Dunkirk carnival"
      Then I see the event "Evening concert" in the group "Dunkirk carnival"

    @board
    Scenario: A group unfolded by hand stays so for the session
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And I have answered "PRESENT" to "Morning parade"
      And I have answered "ABSENT" to "Evening concert"
      And I navigate to the events page
      When I unfold the group "Dunkirk carnival"
      And I go to "Activity" in the navigation
      And I go to "Events" in the navigation
      Then I see the event "Evening concert" in the group "Dunkirk carnival"

    @member
    Scenario: On a wide screen, a folded group unfolds when one of its events opens
      Given the window is expanded
      And I am logged in as a member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And I navigate to the events page
      When I fold the group "Dunkirk carnival"
      And I open the group "Dunkirk carnival" from the agenda
      And I open the event "Evening concert" from the group's page
      Then I see the event "Evening concert" in the group "Dunkirk carnival"

    @board
    Scenario: An event between two events of a group shows after the group
      Given I am logged in as a board member
      And there is a group "Brittany tour" with an event "Rennes" in 3 days and an event "Brest" in 5 days
      And there is an event "Rehearsal" in 4 days
      When I navigate to the events page
      Then the agenda shows the group "Brittany tour" then the event "Rehearsal"

    @board
    Scenario: A group under way shows below the Today mark
      Given I am logged in as a board member
      And there is a group "Brittany tour" with an event "Rennes" yesterday and an event "Brest" tomorrow
      When I navigate to the events page
      Then the first event on screen is "Rennes"
      And I see the event "Rennes" in the group "Brittany tour"

    @board
    Scenario: A group shows whole at the end of a page
      Given I am logged in as a board member
      And there are 19 upcoming events
      And there is a group "Brittany tour" with an event "Rennes" in 25 days and an event "Brest" in 40 days
      And there is an event "Later rehearsal" in 30 days
      When I navigate to the events page
      Then I see the group "Brittany tour" with 2 events

    Scenario: A clash keeps the event in its group
      Given a musician belongs to two bands
      And band A has an event "Rennes" from 18:00 to 20:00 on 2027-06-14
      And band A has an event "Vannes" from 18:00 to 20:00 on 2027-06-15
      And band B has an event "Ball" from 19:00 to 21:00 on 2027-06-15
      And band A's events "Rennes" and "Vannes" are a group "Brittany tour"
      When the musician views the list of all their bands
      Then I see the event "Vannes" in the group "Brittany tour"
      And "Vannes" shows a clash with "Ball"
      And "Ball" shows a clash with "Brittany tour · Vannes"

  Rule: A group has a page of its own

    The line "Part of the group" on an event, and the heading of the group in
    the agenda, lead to the group's page: its name, its dates, and its events
    with my answer to each. The board renames the group there, or deletes it.
    Deleting a group keeps its events, with their answers. Deleting the last
    event of a group deletes the group. On a wide screen, where the agenda
    stays beside an event, the page of an event of a group has a back arrow to
    the group's page, and the group's page has none.

    @member
    Scenario: Open a group from one of its events
      Given I am logged in as a member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And I navigate to the events page
      When I open the event "Morning parade"
      And I open the group "Dunkirk carnival"
      Then I see the heading "Dunkirk carnival"
      And the group lists "Morning parade" then "Evening concert"

    @member
    Scenario: On a wide screen, an event of a group goes back to the group
      Given the window is expanded
      And I am logged in as a member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And I navigate to the events page
      When I open the event "Morning parade"
      And I click the back arrow
      Then the URL matches "/events/groups/[^/?]+$"
      And I see the heading "Dunkirk carnival"
      And there is no back arrow

    @member
    Scenario: The group's page shows an answer given on the event's page
      Given the window is expanded
      And I am logged in as a member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And I navigate to the page of the group "Dunkirk carnival"
      When I open the event "Morning parade"
      And I choose "Present" as my answer
      And I click the back arrow
      Then the group shows my answer "Present" to "Morning parade"

    @member
    Scenario: On a phone, back from a group, the group lights up in the agenda
      Given the window is compact
      And I am logged in as a member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And I navigate to the events page
      When I open the group "Dunkirk carnival" from the agenda
      And I click the back arrow
      Then the group "Dunkirk carnival" lights up in the agenda

    @board
    Scenario: Open a group from the agenda
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And I navigate to the events page
      When I open the group "Dunkirk carnival" from the agenda
      Then I see the heading "Dunkirk carnival"
      And the group lists "Morning parade" then "Evening concert"

    @board
    Scenario: Rename a group
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I navigate to the page of the group "Dunkirk carnival"
      When I rename the group to "Dunkirk carnival 2027"
      Then I see the heading "Dunkirk carnival 2027"

    @board
    Scenario: Deleting a group keeps its events
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And "Regular Member" has answered "PRESENT" to "Morning parade"
      And I navigate to the page of the group "Dunkirk carnival"
      When I delete the group
      Then I am on the "events" page
      And there is no group "Dunkirk carnival"
      And "Regular Member"'s answer to "Morning parade" is still "PRESENT"

    @board
    Scenario: Deleting the last event of a group deletes the group
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I navigate to the events page
      When I open the event "Morning parade"
      And I click the "Edit" link
      And I click the "Delete event" button
      And I confirm the dialog
      Then there is no group "Dunkirk carnival"

  Rule: The calendar feeds show the group

    Each event stays one entry of the calendar feeds. Its title starts with
    the name of its group, then " · " and the event's own: "Dunkirk carnival ·
    Morning parade". Its description gives its type. The band's public
    calendar says the name, the dates and the place of an event only, so it
    leaves the group out.

    @board
    Scenario: The calendar feed names the group of an event
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I have answered "PRESENT" to "Morning parade"
      And I navigate to the profile page
      When I click the "Calendar feeds" link
      And I open the personal calendar feed
      Then the page contains "SUMMARY:Dunkirk carnival · Morning parade"

  Rule: The demo band shows a group

    The demo's festival is a group of three events: a parade, a concert the
    same evening and a serenade the morning after.

    @board
    Scenario: The demo's festival is a group
      Given I am logged in as a board member
      And I opened a demo band
      When I navigate to the demo's events page
      Then I see a group of 3 events
