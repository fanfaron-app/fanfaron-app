Feature: Push notifications

  Musicians receive push notifications for band activity. Preferences have
  their own "Notifications" entry in the band settings, in the "You in this
  band" section available to every member, with a toggle per category: events,
  announcements, pieces (only when the band uses sheet music), expenses (only
  when the band uses the expenses feature) and management. Personal
  notifications addressed to a single member — role, status or attendance
  changes — are always delivered and cannot be muted.

  The pieces category covers the library: a new piece, a new setlist, a piece
  archived or back from the archives. They go to every member but the author.
  A new piece or setlist reaches the band 30 seconds after it was made, if it
  still stands. An archive is sent at once, unless the band has not heard of
  the piece yet.

  # Later, perhaps: wait a few minutes and send one notification for changes
  # made in a row, such as twenty pieces added one after the other.

  A notification about an event names it with its day in full, in the reader's
  language and time zone: "Concert on Saturday, November 22". The app reports
  the time zone it is read in, as it does the language. An all-day event keeps
  its date wherever it is read. The content of notifications is covered by the
  backend tests.

  Background:
    Given I am logged in as a board member

  Scenario: Muting event notifications is remembered
    Given I open the notifications settings page
    When I toggle the "Events" notification
    And I reload the page
    Then the "Events" notification is off

  Scenario: Muting expense notifications is remembered
    Given I open the notifications settings page
    When I toggle the "Expenses" notification
    And I reload the page
    Then the "Expenses" notification is off

  Scenario: Muting piece notifications is remembered
    Given I open the notifications settings page
    When I toggle the "Pieces" notification
    And I reload the page
    Then the "Pieces" notification is off

  Scenario: The notification settings have their own entry
    When I open the band settings
    Then I see the "Notifications" entry in the "You in this band" section

