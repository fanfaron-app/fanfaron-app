Feature: Piece and setlist durations

  A piece can carry its duration, so the board knows how long a setlist lasts
  before it is played. Whoever edits a piece types it in minutes and seconds;
  it stays optional, since plenty of pieces never get timed. Importing a
  MuseScore file fills it in when it is empty (see musescore-import.feature),
  but a duration typed by hand always wins: a score counts every repeat, and
  the band does not always play them.

  A setlist adds up the durations of its tunes, a tune listed twice counting
  twice. When some tunes have no duration, the total says how many are left
  out rather than passing for the whole length. When none has one, no total
  shows at all. Breaks between tunes are not counted. The library list shows
  no duration.

  Background:
    Given there is sheet music in the library

  Rule: Whoever edits a piece gives its duration

    @board
    Scenario: Give a piece its duration
      Given I am logged in as a board member
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      When I edit the piece
      And I fill in "Duration" with "4:30"
      And I leave the editor
      Then the piece lasts "4:30"

    @board
    Scenario: A duration typed with a dot is read as minutes and seconds
      Given I am logged in as a board member
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      When I edit the piece
      And I fill in "Duration" with "4.30"
      And I leave the editor
      Then the piece lasts "4:30"

    @board
    Scenario: A duration can be removed
      Given I am logged in as a board member
      And the piece "Caravan" lasts "4:30"
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      When I edit the piece
      And I clear "Duration"
      And I leave the editor
      Then the piece shows no duration

    @board
    Scenario: A duration that is not minutes and seconds is refused
      Given I am logged in as a board member
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      When I edit the piece
      And I fill in "Duration" with "4:75"
      And I leave the field
      Then I see the text "Enter a duration as minutes:seconds"

  Rule: A setlist shows its total duration

    @member
    Scenario: A setlist adds up the durations of its tunes
      Given the piece "Caravan" lasts "4:30"
      And the piece "Pata Pata" lasts "3:15"
      And I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I open the setlist "Spring Concert"
      Then the setlist lasts "7:45"
      And the tune "Caravan" shows "4:30"

    @member
    Scenario: A tune listed twice counts twice
      Given the piece "Caravan" lasts "4:30"
      And I am logged in as a member
      And I have a setlist "Encore" with tunes "Caravan, Caravan"
      When I open the setlist "Encore"
      Then the setlist lasts "9:00"

    @member
    Scenario: The total says how many tunes have no duration
      Given the piece "Caravan" lasts "4:30"
      And the piece "Pata Pata" has no duration
      And I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I open the setlist "Spring Concert"
      Then the setlist lasts "4:30"
      And the setlist says 1 tune has no duration

    @member
    Scenario: A setlist with no duration at all shows none
      Given the piece "Caravan" has no duration
      And the piece "Pata Pata" has no duration
      And I am logged in as a member
      And I have a setlist "Parade" with tunes "Caravan, Pata Pata"
      When I open the setlist "Parade"
      Then the setlist shows no duration

    @member
    Scenario: A setlist of an hour or more shows hours and minutes
      Given the piece "Caravan" lasts "40:00"
      And the piece "Pata Pata" lasts "32:05"
      And I am logged in as a member
      And I have a setlist "Long Gig" with tunes "Caravan, Pata Pata"
      When I open the setlist "Long Gig"
      Then the setlist lasts "1 h 12 min"

    @member
    Scenario: The list of setlists shows how long each one lasts
      Given the piece "Caravan" lasts "4:30"
      And the piece "Pata Pata" lasts "3:15"
      And I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I navigate to the setlists page
      Then the setlist row "Spring Concert" shows "2 tunes · 7:45"

    @member
    Scenario: An event shows how long its setlists last
      Given the piece "Caravan" lasts "4:30"
      And the piece "Pata Pata" lasts "3:15"
      And I am logged in as a member
      And the setlist "Spring Concert" with tunes "Caravan, Pata Pata" is attached to the event "Town Festival"
      When I navigate to the event "Town Festival"
      Then the setlist "Spring Concert" shows 2 tunes lasting "7:45"
