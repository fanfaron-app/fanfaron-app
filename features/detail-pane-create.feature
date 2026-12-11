Feature: Creating from the empty detail pane

  Beside the list, from 840 wide, the detail pane is empty until an item is
  opened. It says what to do there. Under that hint, a button with a text
  label creates an item. The list's header keeps its own create button: the
  pane's button goes as soon as an item opens, and the header's stays.

  The pane's button does what the header's create button does, for the same
  people: the board for events, setlists and announcements, any member for
  pieces and expense claims. In the all-bands view, it first asks which
  band, as the header does. Offline, it is blocked like any other write. The
  activity feed gets no button: its create button opens a menu of several
  kinds.

  The pieces tab opens the first piece on its own beside the list, so its
  pane shows empty only when that cannot happen, such as offline.

  Background:
    Given I am logged in as a board member
    And the window is expanded

  # The pane offers it under its hint, or under the words of an empty
  # section, which the band may be.
  Scenario Outline: The empty detail pane offers to create
    When I navigate to the <section> page
    Then the detail pane offers "<action>"

    Examples:
      | section       | action           |
      | events        | New event        |
      | setlists      | New setlist      |
      | announcements | New announcement |
      | expenses      | New expense      |

  Scenario: The pane's button opens the creation
    When I navigate to the events page
    And I click the "New event" link in the detail pane
    Then I am on the "new event" page

  Scenario: The button goes once an item opens
    Given there is an event "Opened Gig"
    When I navigate to the events page
    And I open the event "Opened Gig"
    Then the detail pane offers nothing to create
    And I see the "New event" action in the list's header

  Scenario: A member who may not create gets no button
    Given I am logged in as a member
    When I navigate to the events page
    Then the detail pane offers nothing to create

  Scenario: Any member may start an expense claim from the pane
    Given I am logged in as a member
    When I navigate to the expenses page
    Then the detail pane offers "New expense"

  Scenario: The all-bands view asks which band first
    When I navigate to the all-bands events page
    And I click the "New event" button in the detail pane
    Then I see the band picker for "New event"

  Scenario: The activity feed offers nothing to create in its pane
    When I navigate to the activity page
    Then the detail pane offers nothing to create
