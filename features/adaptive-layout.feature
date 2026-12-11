Feature: Adaptive layout across window size classes

  The app adapts on two independent axes, and the point of these scenarios is
  that they are independent: the window size decides the layout, the pointer type
  decides the target sizes. Only the first is covered here — pointer rules need a
  touch-enabled context, which this suite's Desktop Chrome does not provide.

  Material draws two lines by window width. At 600 the bottom navigation bar
  gives way to a rail; at 840 the list-detail layout splits into two panes. The
  window between them is the one this suite would otherwise never visit, since
  every other scenario runs at 1280: a rail with a single pane.

  Background:
    Given I am logged in as a board member

  Scenario: A compact window navigates with the bottom bar
    Given the window is compact
    When I navigate to the events page
    Then I see the bottom navigation bar
    And I do not see the navigation rail
    And a single pane fills the content area

  Scenario: A medium window navigates with the rail but keeps one pane
    Given the window is medium
    When I navigate to the events page
    Then I see the navigation rail
    And I do not see the bottom navigation bar
    And a single pane fills the content area

  Scenario: An expanded window shows list and detail side by side
    Given the window is expanded
    When I navigate to the events page
    Then I see the navigation rail
    And the list and the detail sit side by side

  Scenario: In a medium window a detail replaces the list and the back arrow returns
    Given the window is medium
    And there is an unanswered event "Medium Layout Event"
    When I navigate to the events page
    And I open the event "Medium Layout Event"
    Then a single pane fills the content area
    And I see the heading "Medium Layout Event"
    When I click the back arrow
    Then I see the heading "Events"

  # The FAB and the header's create button are two affordances for one action,
  # and they answer to different thresholds. Nothing but a count catches the
  # window where both are on screen. Beside the list, the empty detail pane
  # offers the action once more, in words (detail-pane-create.feature).
  Scenario Outline: The list offers the primary action exactly once
    Given the window is <size>
    When I navigate to the events page
    Then the list offers the "New event" action exactly once

    Examples:
      | size     |
      | compact  |
      | medium   |
      | expanded |

  # A musician of several bands loses track of the band on the pages with a
  # back arrow, where no logo shows. The bottom bar shows on every page, so its
  # first entry carries the logo of the band and switches it. Two logos can look
  # alike, so those pages also show the name of the band under their title. Both
  # only show when there is another band to switch to. From 600 the rail lists
  # the bands instead.
  Rule: In a compact window a musician of several bands always sees the band

    Scenario: The bottom bar shows the band and switches it
      Given the window is compact
      When I navigate to the events page
      Then the bottom bar shows band A
      When I switch to band B from the bottom bar
      Then I am on the events page of band B
      And the bottom bar shows band B

    Scenario: A page with a back arrow shows the name of the band
      Given the window is compact
      And there is an unanswered event "Compact Band Event"
      When I navigate to the events page
      And I open the event "Compact Band Event"
      Then the header shows the name of band A

    Scenario: A detail of all the bands shows the name of its band
      Given the window is compact
      And there is an unanswered event "Compact All Bands Event"
      When I navigate to the all-bands events page
      And I open the event "Compact All Bands Event"
      Then the header shows the name of band A
