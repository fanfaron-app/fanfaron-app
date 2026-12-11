Feature: Push notifications

  Musicians receive push notifications for band activity. Preferences live in
  the band settings, in the "You in this band" section available to every
  member, with a toggle per category: events, announcements, expenses (only when the band uses
  the expenses feature) and management. Personal notifications addressed to a
  single member — role, status or attendance changes — are always delivered and
  cannot be muted.

  A notification about an event names it with its day in full, in the reader's
  language and time zone: "Concert on Saturday, November 22". The app reports
  the time zone it is read in, as it does the language. An all-day event keeps
  its date wherever it is read. The content of notifications is covered by the
  backend tests.

  Background:
    Given I am logged in as a board member

  Scenario: Muting event notifications is remembered
    Given I open the preferences settings page
    When I toggle the "Events" notification
    And I reload the page
    Then the "Events" notification is off

  Scenario: Muting expense notifications is remembered
    Given I open the preferences settings page
    When I toggle the "Expenses" notification
    And I reload the page
    Then the "Expenses" notification is off
