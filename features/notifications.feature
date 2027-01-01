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

  A change that can be undone at once waits 30 seconds before it reaches the
  band. When the time is up, the notification describes what stands then. A
  change undone in the meantime reaches nobody: an announcement, a piece or an
  event deleted right after it was made, a board invitation withdrawn, a
  deletion of the band cancelled. A typo fixed in the meantime never shows,
  and a setlist copied then renamed is announced by its new name.

  Changes that wait:
  - an event created, cancelled, confirmed, deleted or restored;
  - a musician's answer changed by the board;
  - a role changed, and an invitation onto the board;
  - a line-up that no longer covers a desk;
  - the deletion of the band asked for, or cancelled;
  - an announcement posted;
  - a piece added, archived or brought back;
  - a setlist created or copied;
  - an expense claim submitted.

  For something new, the wait starts when it is created. Editing it does not
  restart the wait. A status change on a new event, or the archiving of a new
  piece, made while its creation waits starts the wait again. The band then
  hears of it once, as it stands. An event confirmed while its creation waits
  reaches the band as new, and the musicians who answered present or maybe
  also hear it is confirmed.

  An event cancelled or deleted before the band heard of it reaches only the
  musicians who already answered present: they alone know it. An event
  cancelled, or a piece archived, before the band heard of it stays untold:
  brought back later, it reaches the band as new. So does an event deleted
  before the band heard of it, then restored.

  Changes that cannot be undone are sent at once: an expense claim reimbursed,
  a musician who leaves or is removed. Whatever the timing, the author never waits for the notifications to go
  out. A notification that cannot wait is sent at once rather than lost. The
  timing is covered by the backend tests (test_services_held_notifications,
  test_services_event_notifications).

  # Later, perhaps: wait a few minutes and send one notification for changes
  # made in a row, such as twenty pieces added one after the other.

  A notification about an event names it with its day in full, in the reader's
  language and time zone: "Concert on Saturday, November 22". An all-day
  event keeps its date wherever it is read. The content of notifications is
  covered by the backend tests (test_services_notifications).

  Tapping a notification opens the page it is about:
  - an event created, cancelled, confirmed or restored, or an answer changed
    by the board: the event;
  - an announcement: the announcement;
  - a piece added, archived or brought back: the piece;
  - a setlist created or copied: the setlist;
  - an expense claim submitted: the claim;
  - expense claims reimbursed: the musician's claims;
  - an export of the band ready: the exports page;
  - an invitation onto the board: the invitation.
  Any other notification opens the app. When the app is already open, it goes
  to the page without reloading. When the thing is gone, the app shows its
  list instead: the events, the announcements, the pieces. Tapping a
  notification is covered by the unit tests (notification-taps.test.ts,
  push.test.ts).

  Background:
    Given I am logged in as a board member

  # One category stands for all: the backend tests cover each of them
  # (test_routers_notifications, test_services_notifications).
  Scenario: Muting event notifications is remembered
    Given I open the notifications settings page
    When I toggle the "Events" notification
    And I reload the page
    Then the "Events" notification is off

  Scenario: The notification settings have their own entry
    When I open the band settings
    Then I see the "Notifications" entry in the "You in this band" section
