Feature: Calendar export

  Musicians can subscribe to ICS calendar feeds for their events. Their own
  feeds hold the events they answered present to, from every band. Each band's
  feeds hold all its events, whether they go or not. Each page says what its
  feeds hold and leads to the other kind.

  Background:
    Given I am logged in as a board member

  Scenario: Personal feed URL returns valid ICS
    Given I navigate to the profile page
    When I click the "Calendar feeds" link
    And I open the personal calendar feed
    Then the page contains "BEGIN:VCALENDAR"

  Scenario: The feed of my confirmed events
    Given I answered present to the confirmed event "Summer Gig"
    And I answered present to the pending event "Maybe Gig"
    And I navigate to the profile page
    When I click the "Calendar feeds" link
    And I open my confirmed calendar feed
    Then the page contains "Summer Gig"
    And the page does not contain "Maybe Gig"

  Scenario: Settings page shows fanfare calendar feed URLs
    Given I open the calendar settings page
    Then I see the text "Calendar feeds"
    And I see the text "All events"
    And I see the text "Confirmed only"

  # The address is not shown: nobody reads it. A webcals: address opens the
  # calendar app of the device, whichever it is, without naming a provider, and
  # asks for TLS: under plain webcal: some apps call http with the secret token.
  # Copying the address stays for the apps that do not take it.
  Scenario: A calendar app subscribes to my own feed
    Given I navigate to the profile page
    When I click the "Calendar feeds" link
    Then calendar apps can subscribe to the "My events" feed

  # Resetting ends every subscription, so it sits in the header behind a
  # confirmation, and a toast says it worked since no address is on screen.
  Scenario: Resetting a band's links asks first and gives new addresses
    Given I open the calendar settings page
    And I note the address of the "All events" feed
    When I reset the calendar links
    Then I see the text "New links created"
    And the "All events" feed has a new address

  Scenario: My own feeds lead to the feeds of each band
    Given I navigate to the profile page
    When I click the "Calendar feeds" link
    And I open the feeds of band A from my own feeds
    Then I am on the "band calendar feeds" page

  Scenario: A band's feeds lead to my own feeds
    Given I open the calendar settings page
    When I click the "Your personal feed" link
    Then I am on the "personal calendar feeds" page

  Scenario: Fanfare feed URL returns valid ICS
    Given I open the calendar settings page
    When I open the fanfare calendar feed
    Then the page contains "BEGIN:VCALENDAR"

  # Per RFC 5545, a DATE end is exclusive: it is the day after the last day.
  Scenario: An all-day event is exported as whole days
    Given there is an all-day event "Summer Residency" from 2027-07-09 to 2027-07-11
    And I open the calendar settings page
    When I open the fanfare calendar feed
    Then the page contains "DTSTART;VALUE=DATE:20270709"
    And the page contains "DTEND;VALUE=DATE:20270712"
