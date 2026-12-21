Feature: Attendance matrix view

  The events page offers a toggle between list and table (matrix) views.
  The matrix shows a cross-table of events x musicians,
  allowing quick attendance editing via tap cycling.

  Background:
    Given I am logged in as a board member
    And there are upcoming events in the fanfare

  Rule: Switching between list and matrix views

    Scenario: The table is one list from the past to the future too
      Given there is an event "Last Week's Gig" 7 days ago
      And I navigate to the events page
      When I select the "Table view" option
      Then the first event row on screen is not over yet
      And the Today mark is just above the screen
      When I scroll the table up
      Then I see the Today mark
      And I see a row for "Last Week's Gig"

    Scenario: Scrolling the table up loads older events
      Given there are 30 events in the past
      And I navigate to the events page
      When I select the "Table view" option
      And I scroll the table up to its start
      Then I see a row for each of the 30 past events
      And I am at the start of the agenda

    Scenario: Switch to table view shows the attendance matrix
      Given I navigate to the events page
      When I select the "Table view" option
      Then I see the attendance matrix with events and musicians

    Scenario: Switch back to list view
      Given I navigate to the events page
      When I select the "Table view" option
      And I select the "List view" option
      Then I see the events list

  Rule: Editing attendance in the matrix

    Board members can edit any cell; regular members can only edit their own.

    Scenario: Board can edit any cell via tap cycling
      Given I navigate to the events page
      When I select the "Table view" option
      And I tap a matrix cell for another musician
      Then the cell cycles through Present, Maybe, Absent, No response

    Scenario: One's own answer cycles without going back to no response
      Given I navigate to the events page
      When I select the "Table view" option
      And I tap my own matrix cell
      Then the cell cycles through Present, Maybe, Absent, then Present again

    Scenario: Non-board can only edit own column
      Given I am logged in as a member
      And I navigate to the events page
      When I select the "Table view" option
      Then I can edit cells in my own column
      And I cannot edit cells in other musicians' columns

  Rule: Attendance on a cancelled event

    An event can be called off on site, after musicians came. In the table,
    the board can still record who came, for their expenses. Everyone sees
    the answers already given there, and only the board changes them. The
    event page keeps its own rules.

    Scenario: Board records who came to a cancelled event
      Given there is a cancelled event "Rained Out" in the fanfare
      And I navigate to the events page
      When I select the "Table view" option
      And I show the cancelled events too
      And I tap the cell of another musician for "Rained Out"
      Then that cell shows Present

    Scenario: Board hides the cancelled events again
      Given there is a cancelled event "Rained Out" in the fanfare
      And I navigate to the events page
      When I select the "Table view" option
      And I show the cancelled events too
      And I hide the cancelled events again
      Then the table has no row for "Rained Out"

    Scenario: Member cannot answer a cancelled event in the table
      Given I am logged in as a member
      And there is a cancelled event "Rained Out" in the fanfare
      And I navigate to the events page
      When I select the "Table view" option
      And I show the cancelled events too
      Then no cell of "Rained Out" can be edited
