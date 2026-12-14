Feature: Notifications about the sheet music library

  Musicians hear about changes to the library of their band: a new piece, a new
  setlist, a piece archived or back from the archives. They can mute these
  notifications with a "Pieces" toggle, next to the other categories.

  Any musician can add a piece; the board creates setlists and, with the
  arrangers of a piece, archives it. Each change sends its notification at
  once. Nobody is told about their own changes.

  The notification settings get their own entry in the band settings, so that
  members find them.

  The content of notifications is covered by the backend tests. The scenarios
  below say what they must do.

  # Later, perhaps: wait a few minutes and send one notification for changes
  # made in a row, such as twenty pieces added one after the other.

  Rule: Musicians hear about new pieces, new setlists and the archives

    Scenario: A new piece is announced
      Given I am a musician of the band
      When another musician adds the piece "Zombie"
      Then I receive "New piece: Zombie"

    Scenario: A new setlist is announced
      Given I am a musician of the band
      When the board creates the setlist "Spring Concert"
      Then I receive "New setlist: Spring Concert"

    Scenario: An archived piece is announced
      Given I am a musician of the band
      When the board archives the piece "Zombie"
      Then I receive "Piece archived: Zombie"

    Scenario: A piece back from the archives is announced
      Given I am a musician of the band
      When the board brings the piece "Zombie" back from the archives
      Then I receive "Piece back in the library: Zombie"

    Scenario: The author of a change is not notified
      Given I am a musician of the band
      When I add the piece "Zombie"
      Then I receive no notification about it

  Rule: A notification opens what it is about

    Scenario: A notification about a piece opens the piece
      Given I received "New piece: Zombie"
      When I open the notification
      Then I see the piece "Zombie"

    Scenario: A notification about a setlist opens the setlist
      Given I received "New setlist: Spring Concert"
      When I open the notification
      Then I see the setlist "Spring Concert"

  Rule: Members find and mute these notifications in the band settings

    Scenario: The notification settings have their own entry
      Given I am logged in as a musician
      When I open the band settings
      Then I see the "Notifications" entry in the "You in this band" section

    Scenario: Muting piece notifications is remembered
      Given I am logged in as a musician
      And I open the notification settings
      When I toggle the "Pieces" notification
      And I reload the page
      Then the "Pieces" notification is off

    Scenario: A musician who muted pieces is not notified
      Given I am a musician of the band
      And I muted the "Pieces" notifications
      When another musician adds the piece "Zombie"
      Then I receive no notification about it
