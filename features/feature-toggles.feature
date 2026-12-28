@feature-toggles
Feature: Optional band features

  The board turns each feature on or off for their band: announcements, events,
  sheet music, setlists and expenses, plus the lineup requirements computed
  inside events. Everything is on by default (opt-out). A disabled section
  leaves the navigation, its pages redirect to the activity feed, and its API
  rejects requests. Setlists depend on sheet music and lineup requirements on
  events, so a dependent switch is unavailable while its parent is off. The
  always-on activity feed has no toggle.

  In the all-bands view a section shows as long as at least one band still has
  it enabled, and aggregated lists skip the bands that turned it off.

  Rule: The board toggles sections from band settings

    @board
    Scenario: A board member sees the section switches
      Given I am logged in as a board member
      And I open the sections settings page
      Then I see the heading "Features"
      And I see a switch for each of "Announcements, Events, Lineup requirements, Sheet music, Setlists, Expenses"

    @member
    Scenario: A regular member has no section settings
      Given I am logged in as a member
      And I navigate to the settings page
      Then I see the "Notifications" entry in the "You in this band" section
      And I do not see the "Features" link

    @board
    Scenario: Disabling a section removes it from the navigation
      Given I am logged in as a board member
      And I open the sections settings page
      When I turn the "Expenses" section off
      Then I do not see "Expenses" in the navigation
      When I turn the "Expenses" section on
      Then I see "Expenses" in the navigation

    @board
    Scenario: Setlists cannot be enabled without sheet music
      Given I am logged in as a board member
      And I open the sections settings page
      Then the "Setlists" switch is enabled
      When I turn the "Sheet music" section off
      Then the "Setlists" switch is disabled

    @board
    Scenario: Lineup requirements cannot be enabled without events
      Given I am logged in as a board member
      And I open the sections settings page
      Then the "Lineup requirements" switch is enabled
      When I turn the "Events" section off
      Then the "Lineup requirements" switch is disabled

  Rule: Disabled sections are unreachable

    @board
    Scenario: A disabled section's page redirects to the activity feed
      Given the "Announcements" section is disabled for my band
      And I am logged in as a board member
      When I navigate to the announcements page
      Then I am on the "activity" page

    @board
    Scenario: A disabled section's API rejects requests
      Given the "Events" section is disabled for my band
      And I am logged in as a board member
      When I request the band's events
      Then the response status is 403

  Rule: Aggregated views skip bands that disabled a section

    @board
    Scenario: The all-bands events list gathers every band by default
      Given there is an event "Bastille Day" in band A
      And there is an event "Harvest Ball" in band B
      And I am logged in as a board member
      When I navigate to the all-bands events page
      Then I see the text "Bastille Day"
      And I see the text "Harvest Ball"

    @board
    Scenario: The all-bands events list omits bands with events disabled
      Given there is an event "Bastille Day" in band A
      And there is an event "Harvest Ball" in band B
      And the "Events" section is disabled for band B
      And I am logged in as a board member
      When I navigate to the all-bands events page
      Then I see the text "Bastille Day"
      But I do not see the text "Harvest Ball"
