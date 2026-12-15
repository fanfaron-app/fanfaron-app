Feature: Notifications wait for a change to settle

  A change that can be undone at once waits 30 seconds before it reaches the
  band. When the time is up, the notification describes what stands then. A
  change undone in the meantime reaches nobody, and a typo fixed in the
  meantime never shows.

  Changes that wait:
  - an event created, cancelled or confirmed;
  - a musician's answer changed by the board;
  - a role changed, and an invitation onto the board;
  - a line-up that no longer covers a desk;
  - the deletion of the band asked for, or cancelled;
  - an announcement posted;
  - a piece added;
  - a setlist created or copied;
  - an expense claim submitted.

  Changes that cannot be undone are sent at once: an expense claim reimbursed,
  a musician who leaves or is removed, an event deleted after the band heard of
  it.

  For something new, the wait starts when it is created. Editing it does not
  restart the wait. Whatever the timing, the author never waits for the
  notifications to go out: the app answers first and sends them after.

  If the app cannot hold a notification back, it sends it at once instead of
  dropping it.

  The content and the recipients of each notification are covered by the
  backend tests.

  Rule: A change undone at once reaches nobody

    Scenario: An announcement deleted right after posting is not sent
      Given a board member posts an announcement
      When they delete it within 30 seconds
      Then no musician is notified

    Scenario: A piece added by mistake is not announced
      Given a musician adds a piece
      When they delete it within 30 seconds
      Then no musician is notified

    Scenario: A board invitation withdrawn at once reaches nobody
      Given a board member picks "Board" as a member's role
      When they withdraw the invitation within 30 seconds
      Then the member is not notified

    Scenario: A deletion of the band cancelled at once reaches nobody
      Given a board member asks to delete the band
      When they cancel the deletion within 30 seconds
      Then no musician is notified

    Scenario: An event created then deleted at once reaches nobody
      Given a board member creates an event
      When they delete it within 30 seconds
      Then no musician is notified

  Rule: The notification shows what stands when it is sent

    Scenario: A typo fixed right after posting does not show
      Given a board member posts the announcement "Rehersal moved"
      When they change it to "Rehearsal moved" within 30 seconds
      Then the musicians are notified of "Rehearsal moved"

    Scenario: A copied setlist renamed at once is announced by its new name
      Given a board member copies the setlist "Spring Concert"
      When they rename the copy "Summer Concert" within 30 seconds
      Then the musicians are notified of "Summer Concert"

  Rule: A change that cannot be undone is sent at once

    Scenario: A reimbursement is sent at once
      When the board reimburses a musician's expense claim
      Then the musician is notified at once
