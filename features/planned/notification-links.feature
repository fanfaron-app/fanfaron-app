Feature: A notification opens what it is about

  Tapping a notification opens the page it is about: the event, the
  announcement, the piece or the setlist. A notification about something that
  has no page of its own, or that is gone, opens the app where it was.

  Rule: A notification opens what it is about

    Scenario: A notification about a piece opens the piece
      Given I received "New piece: Zombie"
      When I open the notification
      Then I see the piece "Zombie"

    Scenario: A notification about a setlist opens the setlist
      Given I received "New setlist: Spring Concert"
      When I open the notification
      Then I see the setlist "Spring Concert"
