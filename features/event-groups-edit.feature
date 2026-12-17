Feature: Editing event groups

  A group has notes, private notes, files and organizers, and an edit page of
  its own. The agenda and the table cut a group at a change of month, and the
  table shows the groups. See also features/event-groups.feature.

  Rule: A group has notes, files and organizers

    The group's page shows its organizers, its notes and its files. Its
    private notes show to the board and to its organizers only.

    @member
    Scenario: A musician reads the notes and files of a group
      Given I am logged in as a member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And the group "Dunkirk carnival" has the notes "Bus at 7 am" and the private notes "Fee: 2,400 euros"
      And the group "Dunkirk carnival" has the file "Road book.pdf"
      When I navigate to the page of the group "Dunkirk carnival"
      Then I see the text "Bus at 7 am"
      And I see the file "Road book.pdf"
      And I do not see the text "Fee: 2,400 euros"

    @member
    Scenario: An organizer of a group reads its private notes
      Given I am logged in as a member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And "Regular Member" organizes the group "Dunkirk carnival"
      And the group "Dunkirk carnival" has the notes "Bus at 7 am" and the private notes "Fee: 2,400 euros"
      When I navigate to the page of the group "Dunkirk carnival"
      Then I see the text "Fee: 2,400 euros"

  Rule: A group over two months shows in each of them

    A group cut by a change of month shows in each month, so that each day
    reads in its month: in the first, with the dates of the whole group; in
    the next, as "continued". Each part shows the ring of the whole group,
    and folding one folds them all.

    @board
    Scenario: A group over two months shows in each of them
      Given I am logged in as a board member
      And there is a group "Lille weekend" with an event "Parade" on the last day of next month and an event "Serenade" on the first day of the month after
      When I navigate to the events page
      Then I see the group "Lille weekend" in the month of "Parade"
      And I see the group "Lille weekend · continued" in the month of "Serenade"

  Rule: The board and the group's organizers edit the group

    The group's page has an edit page, which saves on its own as the event's
    does: the name, the organizers, the notes, the private notes, the files
    and the events of the group. The files follow the limits of an event's.

    "Add events" lists the group's events, checked, with the band's other
    events: those to come, then those over. An event of another group says so: adding it moves it, and a
    group left with no event is deleted. On the group's page, editing is the
    floating button on a phone, as on an event's page, and "New event in this
    group" sits in the header. "New event in this group" opens the
    new event form with the group chosen, whose back arrow returns to the
    group's page. Taking an event out of the group
    keeps the event. A pencil beside each event opens its edit page, and a
    pencil beside the group field of an event's edit page opens the group's.

    The board names the organizers, as it names those of an event. An
    organizer of a group edits it as the board does, and may delete it, but
    names no organizer and makes no event. They add to it only the events they
    organize, and may take any event out of it.

    @board
    Scenario: The board edits the name and the notes of a group
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "Edit the group" link
      And I fill in "Group name" with "Dunkirk carnival 2027"
      And I write "Bus at 7 am" in the notes of the group
      And I leave the editor
      Then I see the heading "Dunkirk carnival 2027"
      And I see the text "Bus at 7 am"

    @board
    Scenario: Add events to a group
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And there is an event "Evening concert" in 4 days
      And there is a group "Bergues carnival" with an event "Masked ball" in 5 days
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "Edit the group" link
      And I add the events "Evening concert" and "Masked ball" to the group
      Then the group lists "Morning parade", "Evening concert" and "Masked ball"
      And there is no group "Bergues carnival"

    @board
    Scenario: An event on its way into the group waits in the sheet
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And there is an event "Evening concert" in 4 days
      And the server holds back new events of a group
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "Edit the group" link
      And I click the "Add events" button
      And I tick "Evening concert" in the sheet of events
      Then the event "Evening concert" waits for the server in the sheet
      When the server answers
      Then the event "Evening concert" is ticked in the sheet

    @board
    Scenario: The sheet of events keeps its height as it closes
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And there are 8 upcoming events
      And the window is compact
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "Edit the group" link
      And I open the sheet of the group's events
      Then the sheet keeps its height while it closes

    @board
    Scenario: Take an event out of a group from its edit page
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "Edit the group" link
      And I take "Evening concert" out of the group
      Then the group lists "Morning parade"
      And there is an event "Evening concert" in the agenda

    @board
    Scenario: Make a new event in a group
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "Edit the group" link
      And I click the "New event in this group" link
      And I fill in "name" with "Sunday serenade"
      And I fill in "start date" with "2027-06-16T11:00"
      And I click the "Create event" button
      Then the event is part of the group "Dunkirk carnival"

    @board
    Scenario: Open the group from the edit page of one of its events
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I navigate to the events page
      When I open the event "Morning parade"
      And I click the "Edit" link
      And I click the "Edit the group" link
      Then the "Group name" field has value "Dunkirk carnival"

    @board
    Scenario: Back from a new event of a group, the group's page shows
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "New event in this group" link
      And I click the back arrow
      Then the URL matches "/events/groups/[^/?]+$"
      And I see the heading "Dunkirk carnival"

    @board
    Scenario: On a phone, the group's page edits from its floating button
      Given the window is compact
      And I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "Edit the group" link
      Then the "Group name" field has value "Dunkirk carnival"
      And I see the "New event in this group" link

    @board
    Scenario: Attach a file to a group
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "Edit the group" link
      And I attach the file "road-book.pdf" to the group
      And I leave the editor
      Then I see the file "road-book.pdf"

    @board
    Scenario: The board names the organizers of a group
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "Edit the group" link
      And I add "Regular Member" to the organizers of the group
      And I leave the editor
      Then "Regular Member" is an organizer of the group

    @member
    Scenario: An organizer of a group edits it and adds the events they organize
      Given I am logged in as a member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And "Regular Member" organizes the group "Dunkirk carnival"
      And there is an event "Evening concert" in 4 days
      And "Regular Member" organizes the event "Evening concert"
      And there is an event "Rehearsal" in 5 days
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "Edit the group" link
      Then the events I can add are "Evening concert"
      And I cannot name the organizers of the group
      And I see the "Delete the group" button

    @member
    Scenario: An organizer of a group edits each of its events
      Given I am logged in as a member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And "Regular Member" organizes the group "Dunkirk carnival"
      And I navigate to the events page
      When I open the event "Morning parade"
      Then I see the "Edit" link

    @member
    Scenario: An organizer of a group opens one of its events from the group's edit page
      Given I am logged in as a member
      And there is a group "Dunkirk carnival" with the event "Morning parade"
      And "Regular Member" organizes the group "Dunkirk carnival"
      And I navigate to the page of the group "Dunkirk carnival"
      When I click the "Edit the group" link
      And I click the "Edit Morning parade" link
      Then the "Name" field has value "Morning parade"
      And I see the "Start date" label

  Rule: The table view shows the groups

    In the table, the events of a group follow each other, gathered as in the
    agenda, and cut by a change of month in the same way. A narrow column on
    the left holds the group's name, written upwards beside its events, and
    leads to the group's page. Beside a part too short for the name, and on a
    phone, only the bar shows, and the name comes on hover.

    @board
    Scenario: The table shows the name of a group beside its events
      Given I am logged in as a board member
      And there is a group "Dunkirk carnival" with the events "Morning parade" and "Evening concert"
      When I navigate to the events page
      And I switch to the table view
      Then the table shows the group "Dunkirk carnival" beside "Morning parade" and "Evening concert"
      When I click the group "Dunkirk carnival" in the table
      Then I see the heading "Dunkirk carnival"
