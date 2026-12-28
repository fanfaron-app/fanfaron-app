Feature: Sheet music

  The band keeps a shared library of sheet music. Each piece — a tune the band
  plays — groups several parts, one PDF per instrument and sometimes more than
  one for the same instrument. Opening a piece lists its parts, each named after
  its desk with a small view of its first page, the reader's own first; the
  extra files follow in a list of their own. Opening a part reads it
  full-screen, where any other instrument's part is a switch away; that switch
  then holds from piece to piece, since a reader working through the library
  stays on the same desk. A
  piece with nothing written for that desk says so, rather than quietly handing
  over somebody else's part. Any musician can add pieces and upload parts; the
  instrument of each part is guessed from the file name, and a single part may
  belong to several instruments, including ones the band does not play, such
  as the conductor's score. A piece credits the people who arranged it,
  members of the band or not, and editing or deleting one is restricted to the
  board. A piece the band no longer plays can be archived: it leaves the list
  but stays within reach.

  Background:
    Given there is sheet music in the library

  Rule: A musician browses and reads the library

    @member
    Scenario: A member sees the sheet music page
      Given I am logged in as a member
      And I navigate to the sheet music page
      Then I see the heading "Sheet music"
      And I see the "New piece" link

    @member
    Scenario: A piece lists its parts by desk
      Given I am logged in as a member
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      Then I see a part for my favourite instrument

    @member
    Scenario: Read another instrument's part
      Given I am logged in as a member
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      And I open the "Tuba" part
      Then I am reading the "Tuba" part

    @member
    Scenario: The instrument I switched to holds when I open another piece
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      And I open the "Tuba" part
      And I leave full-screen
      When I open the piece "Pata Pata"
      And I view the part full-screen
      Then I am still reading the "Tuba" part
      And there is no part for that instrument

  Rule: Reading sheet music full-screen

    The play button of a tune in the library opens it straight in the reader,
    on the musician's desk. Swiping to the neighbouring tune keeps the reader
    on the desk they picked, just as opening one from the list does.

    @member
    Scenario: Play a tune from the library
      Given I am logged in as a member
      And I navigate to the sheet music page
      When I play the piece "Caravan" from the library
      Then I am reading full-screen
      And I see the piece "Caravan"

    @member
    Scenario: Swiping to another piece stays full-screen
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      And I view the part full-screen
      And I swipe to the next piece
      Then I am still reading full-screen
      And I see the piece "Pata Pata"

    @member
    Scenario: The instrument I switched to holds across pieces
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      And I open the "Trumpet" part
      And I swipe to the next piece
      Then I see the piece "Pata Pata"
      And I am still reading the "Trumpet" part

    @member
    Scenario: The next piece has nothing written for that instrument
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      And I open the "Tuba" part
      And I swipe to the next piece
      Then I see the piece "Pata Pata"
      And I am still reading the "Tuba" part
      And there is no part for that instrument

  Rule: Zooming into a part

    A musician can zoom into the part being read for a closer look at a
    passage: with a pinch or a double tap on a touch screen, with Ctrl and the
    wheel or the + and − keys on a computer, or with the buttons of the
    reader's bar. While zoomed, the sheet moves under the finger rather than
    going to the next piece, and on a computer the mouse drags it around. The
    zoom ends with the part: the next piece opens at the width of the page
    again.

    @member
    Scenario: Zoom into a part with the buttons
      Given I am logged in as a member
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      And I open the "Tuba" part
      And I zoom in
      Then the part is zoomed to "125%"
      When I go back to the page width
      Then the part is at the width of the page

    @member
    Scenario: A double tap zooms in and back out
      Given I am logged in as a member
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      And I open the "Tuba" part
      And I double-tap the part
      Then the part is zoomed to "200%"
      When I double-tap the part
      Then the part is at the width of the page

    @member
    Scenario: Drag a zoomed part with the mouse
      Given I am logged in as a member
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      And I open the "Tuba" part
      And I zoom in
      And I drag the part up and to the left with the mouse
      Then the part shows a passage further right and further down

    @member
    Scenario: A zoomed part does not swipe to the next piece
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      And I open the "Tuba" part
      And I zoom in
      And I swipe across the part
      Then I see the piece "Caravan"

    @member
    Scenario: The next piece opens at the width of the page
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      And I open the "Trumpet" part
      And I zoom in
      And I go to the next piece in the reader
      Then I see the piece "Pata Pata"
      And the part is at the width of the page

  Rule: A piece can carry extra files

    @member
    Scenario: Open a piece's conductor score
      Given I am logged in as a member
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      Then I can open the file "Caravan - Conductor.mscz"

    @member
    Scenario: The extra files are listed apart from the parts
      Given I am logged in as a member
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      Then the file "Caravan - Conductor.mscz" is listed under "Other files"
      And the "Tuba" part is listed under "Parts"

  Rule: A musician adds sheet music

    @member
    Scenario: Add a piece with a part
      Given I am logged in as a member
      And I navigate to the new piece page
      When I fill in "Title" with "Sir Duke"
      And I attach the part file "Sir Duke - Trumpet.pdf"
      And I click the "Create piece" button
      Then I see the heading "Sir Duke"

    @member
    Scenario: The instrument is guessed from the file name
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the part file "Zombie - Trombone.pdf"
      Then the part is assigned to "Trombone"

  Rule: The instrument is guessed from the file name in any language

    The file name is searched for the instrument's name in every language of
    the app, so a part named in English is recognised in a French band. A few
    common abbreviations count too, and the words for a full score point to
    the conductor.

    @member
    Scenario: An instrument named in another language is recognised
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the part file "Zombie - Posaune.pdf"
      Then the part is assigned to "Trombone"

    @member
    Scenario: An abbreviation is recognised
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the part file "Zombie - Tpt 1.pdf"
      Then the part is assigned to "Trumpet"

    @member
    Scenario: A full score is recognised as the conductor's
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the part file "Zombie - Full score.pdf"
      Then the part is assigned to "Conductor"

  Rule: A piece holds parts for instruments the band does not play

    The band's instruments are its line-up. Any other instrument of the
    catalog, the conductor first, can still carry parts. It shows when adding
    parts and in the reader, never in attendance, sections or the choice of a
    musician's instrument. Picking it adds it to the band off the line-up:
    there is no setting to change.

    @member
    Scenario: Add a part for an instrument the band does not play
      Given I am logged in as a member
      And I navigate to the new piece page
      When I fill in "Title" with "Sir Duke"
      And I attach the part file "Sir Duke.pdf"
      And I assign the part to the other instrument "Conductor"
      And I click the "Create piece" button
      Then the "Conductor" part is listed under "Parts"

    @member
    Scenario: Read the conductor's score
      Given I am logged in as a member
      And the piece "Caravan" has a part for "Conductor"
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      And I open the "Conductor" part
      Then I am reading the "Conductor" part

    @member
    Scenario: The reader offers another instrument only once the band has parts for it
      Given I am logged in as a member
      And the piece "Caravan" has a part for "Conductor"
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      And I open the "Trumpet" part
      And I open the reader's instrument choice
      Then the reader offers "Conductor" among the other instruments
      And the reader does not offer "Banjo"

    @board
    Scenario: An instrument off the line-up stays out of the band's instruments
      Given I am logged in as a board member
      And the piece "Caravan" has a part for "Conductor"
      When I navigate to the instruments page
      Then I see the text "Trumpet"
      And I do not see the text "Conductor"

    @member
    Scenario: An instrument off the line-up is not offered as my instrument
      Given I am logged in as a member
      And the piece "Caravan" has a part for "Conductor"
      When I open the preferences settings page
      Then my instrument choices do not offer "Conductor"

  Rule: A piece credits whoever arranged it

    Credits are read on the piece, under its title. Naming nobody is allowed —
    plenty of tunes come from nowhere in particular.

    @member
    Scenario: Credits name the arrangers under the title
      Given I am logged in as a member
      And the piece "Caravan" is arranged by the member "Regular Member"
      And the piece "Caravan" is also arranged by "Serge Karamasov"
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      Then the piece is credited to "Regular Member and Serge Karamasov"

    @member
    Scenario: A piece nobody is credited for shows when it arrived
      Given I am logged in as a member
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      Then the piece shows the day it was added

    @board
    Scenario: The board credits a member and someone from outside the band
      Given I am logged in as a board member
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      When I click the "Edit" link
      And I credit the member "Regular Member" as an arranger
      And I credit "Toshiko Akiyoshi" as an arranger
      And I leave the editor
      Then the piece is credited to "Regular Member and Toshiko Akiyoshi"

  Rule: The board and the piece's arrangers edit it

    Anybody may add a piece, and is credited as its arranger by default. Once it
    is in, the board and the members credited as its arrangers may change it
    and delete it; the others read it. Crediting another member gives them the
    same rights, and taking a credit off takes them away.

    @member
    Scenario: A member who added a piece without a credit cannot edit it
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And I navigate to the sheet music page
      When I open the piece "Pata Pata"
      Then I do not see the "Edit" action

    @member
    Scenario: A member cannot edit someone else's piece
      Given I am logged in as a member
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      Then I do not see the "Edit" action

    @board
    Scenario: The board can edit any piece
      Given I am logged in as a board member
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      Then I see the "Edit" action

    @member
    Scenario: A member credited as an arranger can edit the piece
      Given I am logged in as a member
      And the piece "Caravan" is arranged by the member "Regular Member"
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      Then I see the "Edit" action

  Rule: A piece carries the band's notes

    Its form, its key, a recording to listen to: what the band notes about a
    piece shows on it, above its parts. Whoever edits the piece writes them.

    @board
    Scenario: Notes written on a piece show on it
      Given I am logged in as a board member
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      When I edit the piece
      And I fill in "Notes" with "Bridge twice before the coda"
      And I leave the field
      Then the edit is saved
      When I navigate to the sheet music page
      And I open the piece "Caravan"
      Then I see the text "Bridge twice before the coda"

  Rule: Pieces the band no longer plays step aside

    The board archives a piece once the band stops playing it. The list then
    leaves it out, so what the band plays now is not lost among years of old
    tunes. A toggle in the header, beside the search, shows the archived pieces
    instead, and the title says so. The search opens from the header too, in
    place of its title. Out of the archives, a search looks through the
    archived pieces too, marked, so a piece nobody plays any more is never
    taken for deleted. The toggle is off on every visit, and stays on in
    another band. An archived piece stays in its setlists, and its parts stay
    readable.

    @board
    Scenario: The board archives a piece
      Given there is a piece "Nostalgia"
      And I am logged in as a board member
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      When I edit the piece
      And I turn on "Archived"
      And I leave the editor
      Then the piece is marked "Archived"
      When I navigate to the sheet music page
      Then the piece "Caravan" is not in the list

    @member
    Scenario: The archives show only the archived pieces
      Given there is a piece "Nostalgia"
      And the piece "Caravan" is archived
      And I am logged in as a member
      And I navigate to the sheet music page
      When I open the archived pieces
      Then I see the heading "Archived sheet music"
      And the piece "Caravan" is not marked archived
      And the piece "Nostalgia" is not in the list

    @board
    Scenario: The archives stay open in another band
      Given I am logged in as a board member
      And the window is compact
      And I navigate to the sheet music page
      When I open the archived pieces
      And I switch to band B from the bottom bar
      Then I am on the sheet music page of band B
      And I see the heading "Archived sheet music"
      And the archived pieces are shown

    @board
    Scenario: A piece brought back from the archives stays in the list
      Given there is a piece "Nostalgia"
      And the piece "Caravan" is archived
      And I am logged in as a board member
      And I navigate to the sheet music page
      And I open the archived pieces
      And I open the piece "Caravan"
      When I edit the piece
      And I turn off "Archived"
      And I leave the editor
      Then the piece "Caravan" is not marked archived
      And the piece "Nostalgia" is in the list

    @member
    Scenario: A search finds archived pieces too
      Given the piece "Caravan" is archived
      And I am logged in as a member
      And I navigate to the sheet music page
      When I search for the piece "Carav"
      Then the piece "Caravan" is listed as archived

    @member
    Scenario: An archived piece opened from a search stays in the list
      Given there is a piece "Nostalgia"
      And the piece "Caravan" is archived
      And I am logged in as a member
      And I navigate to the sheet music page
      When I search for the piece "Carav"
      And I open the piece "Caravan"
      And I close the search
      Then I see the heading "Archived sheet music"
      And the piece "Caravan" is in the list

    @member
    Scenario: An archived piece says so
      Given the piece "Caravan" is archived
      And I am logged in as a member
      And I navigate to the sheet music page
      And I open the archived pieces
      When I open the piece "Caravan"
      Then the piece is marked "Archived"
      And I see a part for my favourite instrument

    @member
    Scenario: An archived piece stays in its setlists
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      And the piece "Caravan" is archived
      When I play the setlist "Spring Concert" from the setlists view
      Then I am reading the tune "Caravan"
