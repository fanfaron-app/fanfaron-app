Feature: Setlists

  A setlist is an ordered, reusable list of tunes. It belongs to the band — not
  to a single event — and can be attached to several events at once. Its order
  lives in one place: reordering a setlist changes it everywhere it is used.
  Setlists sit alongside the pieces in the sheet music library, under their own
  view. Reading a tune from a setlist follows the setlist order rather than the
  alphabetical library order. A setlist and its tunes open like the library
  does; a play button reads them full-screen. Only the board creates and edits
  setlists; every musician can browse them and read along.

  # Reordering tunes within a setlist, and reordering the setlists attached to an
  # event, are both done by drag & drop; that behaviour is covered by the backend
  # tests (test_routers_setlists) rather than here, as driving the drag-and-drop
  # library reliably from Playwright is brittle.

  Background:
    Given there is sheet music in the library

  Rule: The board manages setlists in the sheet music library

    @board
    Scenario: Setlists have their own view in the library
      Given I am logged in as a board member
      And I navigate to the sheet music page
      When I open the "Setlists" library tab
      Then I see the "New setlist" link

    @board
    Scenario: Create a setlist
      Given I am logged in as a board member
      And I navigate to the setlists view
      When I create the setlist "Spring Concert"
      Then I see the setlist "Spring Concert"

    @board
    Scenario: Rename a setlist
      Given I am logged in as a board member
      And I have a setlist "Spring Concert"
      When I rename the setlist to "Summer Concert"
      Then I see the setlist "Summer Concert"

    @board
    Scenario: A setlist keeps its name until it is given a new one
      Given I am logged in as a board member
      And I have a setlist "Spring Concert"
      When I clear the setlist name
      Then I see the text "The name is required"
      And I see the setlist "Spring Concert"

    @board
    Scenario: Delete a setlist keeps the pieces
      Given I am logged in as a board member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I delete the setlist "Spring Concert"
      Then I do not see the setlist "Spring Concert"
      And the piece "Caravan" is still in the library

    @board
    Scenario: A delete the server refuses keeps the dialog open with the reason
      Given I am logged in as a board member
      And I have a setlist "Spring Concert"
      And the server is slow to refuse deleting setlists
      When I confirm deleting the setlist "Spring Concert"
      Then the dialog waits for the server
      And the dialog then says "Couldn't delete the setlist"

    @board
    Scenario: Duplicate a setlist
      Given I am logged in as a board member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I duplicate the setlist "Spring Concert"
      Then I am editing the setlist "Spring Concert (copy)"
      And the setlist lists "Caravan" then "Pata Pata"
      And I see the setlist "Spring Concert"

  Rule: The board picks the tunes from the library

    The tunes come from a sheet that lists the band's library. Each tap adds
    the tune at the end of the setlist, and the sheet stays open for the next
    one. A tune already in the setlist shows its positions; picking it again
    adds it once more. The last tune added can be taken back from the sheet.
    The sheet searches titles and composers. As in the library, it leaves the
    archived pieces out until asked for them, but a search looks through them
    too.

    @board
    Scenario: Add tunes to a setlist in order
      Given I am logged in as a board member
      And I have a setlist "Spring Concert"
      When I add the tunes "Caravan, Pata Pata" to the setlist
      Then the setlist lists "Caravan" then "Pata Pata"

    @board
    Scenario: The same tune can appear twice in a setlist
      Given I am logged in as a board member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I add the tune "Caravan" to the setlist
      Then "Caravan" appears twice in the setlist

    @board
    Scenario: The sheet shows where a tune already is
      Given I am logged in as a board member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata, Caravan"
      When I open the sheet to add tunes
      Then the sheet shows "Caravan" at positions 1 and 3

    @board
    Scenario: Undo the last tune added
      Given I am logged in as a board member
      And I have a setlist "Spring Concert" with tunes "Caravan"
      When I add the tune "Pata Pata" to the setlist
      And I undo the last tune added
      Then "Caravan" is in the setlist
      And "Pata Pata" is not in the setlist

    @board
    Scenario: Find a tune by its composer
      Given I am logged in as a board member
      And I have a setlist "Spring Concert"
      And the piece "Caravan" is by "Duke Ellington"
      When I open the sheet to add tunes
      And I search the sheet for "ellington"
      Then the sheet offers "Caravan"

    @board
    Scenario: Archived pieces are offered only on demand
      Given I am logged in as a board member
      And I have a setlist "Spring Concert"
      And I have added the piece "Car Wash"
      And the piece "Car Wash" is archived
      When I open the sheet to add tunes
      Then the sheet does not offer "Car Wash"
      When I include the archived pieces
      Then the sheet offers "Car Wash"

    @board
    Scenario: A search in the sheet finds archived pieces too
      Given I am logged in as a board member
      And I have a setlist "Spring Concert"
      And I have added the piece "Car Wash"
      And the piece "Car Wash" is archived
      When I open the sheet to add tunes
      And I search the sheet for "wash"
      Then the sheet offers "Car Wash" as archived

    @board
    Scenario: The sheet keeps its height while a search narrows the list
      Given I am logged in as a board member
      And the window is expanded
      And I have a setlist "Spring Concert"
      When I open the sheet to add tunes
      Then the sheet keeps its height when I search for "no such tune"

    @board
    Scenario: A slow add shows that it is under way
      Given I am logged in as a board member
      And I have a setlist "Spring Concert"
      And the server is slow to add tunes
      When I open the sheet to add tunes
      And I tap "Caravan" in the sheet
      Then the sheet says "Adding Caravan…" while "Caravan" is being added
      And the sheet then says "Caravan added at #1"

    @board
    Scenario: Remove a tune from a setlist without deleting the piece
      Given I am logged in as a board member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I remove the tune "Caravan" from the setlist
      Then "Pata Pata" is in the setlist
      And "Caravan" is not in the setlist
      And the piece "Caravan" is still in the library

  Rule: Setlists are reusable across events

    The event's edit page picks its setlists from a sheet of ticks. Ticking a
    setlist attaches it to the event, unticking detaches it. Detaching asks for
    no confirmation: it deletes nothing, and ticking the setlist again brings
    it back, at the end of the event's setlists.

    @board
    Scenario: Attach setlists to an event from its edit page
      Given I am logged in as a board member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      And there is a setlist "Encores"
      When I edit the event "Town Festival"
      And I tick the setlists "Spring Concert, Encores" for the event
      Then the event shows the setlist "Spring Concert"
      And the event shows the setlist "Encores"

    @board
    Scenario: Untick a setlist to detach it from the event
      Given I am logged in as a board member
      And the setlist "Spring Concert" with tunes "Caravan" is attached to the event "Town Festival"
      When I edit the event "Town Festival"
      And I untick the setlist "Spring Concert" for the event
      Then the event "Town Festival" no longer shows the setlist "Spring Concert"

    @board
    Scenario: Detaching a setlist from one event keeps it on the others
      Given I am logged in as a board member
      And the setlist "Spring Concert" is attached to the events "Town Festival" and "Charity Parade"
      When I detach the setlist "Spring Concert" from the event "Town Festival"
      Then the event "Town Festival" no longer shows the setlist "Spring Concert"
      And the event "Charity Parade" still shows the setlist "Spring Concert"

  Rule: Setlists the band no longer plays step aside

    The board archives a setlist once the band no longer plays it. The setlists
    view then leaves it out, so this season's setlists are not lost among the
    old ones. A toggle in the header shows the archived setlists instead, and
    the title says so. The toggle is off on every visit, and stays on in
    another band or in all of them. The events keep the setlists they had,
    archived or not, and the sheet that picks an event's setlists only offers
    the active ones. A copy of an archived setlist is active: a setlist is
    copied to be played again.

    @board
    Scenario: The board archives a setlist
      Given I am logged in as a board member
      And I have a setlist "Old Tour"
      When I archive the setlist "Old Tour"
      Then I do not see the setlist "Old Tour"

    @member
    Scenario: The archives show only the archived setlists
      Given I am logged in as a member
      And there is a setlist "Spring Concert"
      And there is a setlist "Old Tour"
      And the setlist "Old Tour" is archived
      When I navigate to the setlists view
      And I open the archived setlists
      Then I see the heading "Archived sheet music"
      And the setlist "Old Tour" is in the list
      And the setlist "Spring Concert" is not in the list

    @board
    Scenario: The archives stay open in all my bands
      Given I am logged in as a board member
      And there is a setlist "Old Tour"
      And the setlist "Old Tour" is archived
      And the window is compact
      When I navigate to the setlists view
      And I open the archived setlists
      And I switch to all my bands from the bottom bar
      Then I see the heading "Archived sheet music"
      And the archived setlists are shown
      And the setlist "Old Tour" is in the list

    @member
    Scenario: An event keeps its archived setlist
      Given I am logged in as a member
      And the setlist "Old Tour" with tunes "Caravan" is attached to the event "Town Festival"
      And the setlist "Old Tour" is archived
      When I navigate to the event "Town Festival"
      Then the event shows the setlist "Old Tour"

    @board
    Scenario: An event only offers the active setlists
      Given I am logged in as a board member
      And there is a setlist "Spring Concert"
      And there is a setlist "Old Tour"
      And the setlist "Old Tour" is archived
      When I edit the event "Town Festival"
      Then the setlists sheet offers "Spring Concert"
      But the setlists sheet does not offer "Old Tour"

    @board
    Scenario: An archived setlist on an event can still be detached
      Given I am logged in as a board member
      And the setlist "Old Tour" with tunes "Caravan" is attached to the event "Town Festival"
      And the setlist "Old Tour" is archived
      When I edit the event "Town Festival"
      And I untick the setlist "Old Tour" for the event
      Then the event "Town Festival" no longer shows the setlist "Old Tour"

    @board
    Scenario: A copy of an archived setlist is active
      Given I am logged in as a board member
      And I have a setlist "Old Tour" with tunes "Caravan"
      And the setlist "Old Tour" is archived
      When I duplicate the setlist "Old Tour"
      Then I see the setlist "Old Tour (copy)"

  Rule: A search finds a setlist by its name

    The search opens from the header, in place of its title, as in the pieces
    list. It looks at the names of the setlists, whatever the accents and the
    case. Out of the archives, it looks through the archived setlists too, so a
    setlist the band no longer plays is never taken for deleted. It works offline, as the setlists
    view does.

    @member
    Scenario: Find a setlist by its name
      Given I am logged in as a member
      And there is a setlist "Fête de la musique"
      And there is a setlist "Spring Concert"
      When I navigate to the setlists view
      And I search for the setlist "fete"
      Then the setlist "Fête de la musique" is in the list
      And the setlist "Spring Concert" is not in the list

    @member
    Scenario: A search finds archived setlists too
      Given I am logged in as a member
      And there is a setlist "Old Tour"
      And the setlist "Old Tour" is archived
      When I navigate to the setlists view
      And I search for the setlist "old"
      Then the setlist "Old Tour" is listed as archived

  Rule: An event shows its setlists compactly

    Each setlist is one row, as in the library: the row opens the setlist, the
    round button beside it reads it from its first tune.

    @member
    Scenario: Opening a setlist from an event shows the setlist
      Given I am logged in as a member
      And the setlist "Spring Concert" with tunes "Caravan, Pata Pata" is attached to the event "Town Festival"
      When I navigate to the event "Town Festival"
      And I open the setlist "Spring Concert" from the event
      Then I see the heading "Spring Concert"

    @member
    Scenario: An event lists its setlists as compact cards
      Given I am logged in as a member
      And the setlist "Spring Concert" with tunes "Caravan, Pata Pata" is attached to the event "Town Festival"
      When I navigate to the event "Town Festival"
      Then the setlist "Spring Concert" shows 2 tunes
      But I do not see the tune "Caravan" listed on the event page

    @member
    Scenario: Playing a setlist from an event reads its first tune
      Given I am logged in as a member
      And the setlist "Spring Concert" with tunes "Caravan, Pata Pata" is attached to the event "Town Festival"
      When I navigate to the event "Town Festival"
      And I play the setlist "Spring Concert"
      Then I am reading the tune "Caravan"
      And I am reading full-screen
      And I am reading in the context of the setlist "Spring Concert"

  Rule: A setlist opens like the library, and its play buttons read it

    Opening a setlist, or one of its tunes, shows the piece and its files, as
    the library does. Each setlist and each of its tunes has a play button that
    opens the full-screen reader: a setlist's starts on its first tune.

    @member
    Scenario: Opening a setlist does not start reading
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I open the setlist "Spring Concert"
      Then I am not reading full-screen

    @member
    Scenario: Playing a setlist reads its first tune full-screen
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I play the setlist "Spring Concert" from the setlists view
      Then I am reading the tune "Caravan"
      And I am reading full-screen
      And I am reading in the context of the setlist "Spring Concert"

    @member
    Scenario: Opening a tune from a setlist shows its piece
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I open the tune "Pata Pata" from the setlist "Spring Concert"
      Then I am not reading full-screen

    @member
    Scenario: Playing a tune from a setlist reads it full-screen
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I play the tune "Pata Pata" from the setlist "Spring Concert"
      Then I am reading the tune "Pata Pata"
      And I am reading full-screen

    @member
    Scenario: Playing the tune already open reads it again
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I play the tune "Pata Pata" from the setlist "Spring Concert"
      And I leave full-screen
      And I play the tune "Pata Pata" again
      Then I am reading full-screen

    @member
    Scenario: Leaving the reader lands on the tune and its files
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I play the tune "Pata Pata" from the setlist "Spring Concert"
      And I leave full-screen
      Then I am not reading full-screen

    @member
    Scenario: Opening a piece from the library does not start reading
      Given I am logged in as a member
      And I navigate to the sheet music page
      When I open the piece "Caravan"
      Then I am not reading full-screen

    @member
    Scenario: A tune with nothing written for the band opens as a piece
      Given I am logged in as a member
      And the piece "Field Recording" has no part
      And I have a setlist "Spring Concert" with tunes "Caravan, Field Recording"
      When I play the tune "Field Recording" from the setlist "Spring Concert"
      Then I am not reading full-screen

  Rule: Back closes the reader

    Changing tune in the reader does not pile up history. Back closes the
    reader and returns to where it was opened, however many tunes were read.

    @member
    Scenario: Back from the reader returns to the setlists view
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata, Seven Nation Army"
      When I play the setlist "Spring Concert" from the setlists view
      And I read the next tune
      And I read the next tune
      And I go back
      Then I am on the setlists view, not reading

    @member
    Scenario: Back from a reader opened on a tune returns to that tune
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I open the tune "Caravan" from the setlist "Spring Concert"
      And I view the part full-screen
      And I read the next tune
      And I go back
      Then I am not reading full-screen
      And I am reading the tune "Caravan"

    @member
    Scenario: Leaving the reader opened on a tune, back leaves the tune
      Given the window is compact
      And I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I open the tune "Caravan" from the setlist "Spring Concert"
      And I view the part full-screen
      And I leave full-screen
      And I go back
      Then I am on the setlist "Spring Concert"

    @member
    Scenario: Back closes the reader after picking a tune from its list
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata, Seven Nation Army"
      When I play the setlist "Spring Concert" from the setlists view
      And I pick the tune "Seven Nation Army" in the reader
      And I go back
      Then I am on the setlists view, not reading

  Rule: Reading a tune from a setlist follows the setlist order

    @member
    Scenario: The setlist reads in its own order, not the alphabet
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Seven Nation Army, Caravan"
      When I open the tune "Seven Nation Army" from the setlist "Spring Concert"
      Then the setlist reads "Seven Nation Army" then "Caravan"

  Rule: With a mouse, arrows beside the sheet go to the next tune

    With a mouse, arrows show at mid-height on each side of the sheet while
    the mouse moves, and lead to the previous and next tune. They fade out
    once the mouse stays still, so they do not cover the staves. A zoomed
    sheet has none: there, a mouse drag moves the sheet.

    @member
    Scenario: With a mouse, the arrow beside the sheet goes to the next tune
      Given I am logged in as a member
      And I have a setlist "Spring Concert" with tunes "Caravan, Pata Pata"
      When I play the setlist "Spring Concert" from the setlists view
      And I move the mouse over the sheet
      Then I see the arrow on the right of the sheet
      And I do not see an arrow on the left of the sheet
      When I click the arrow on the right of the sheet
      Then I am reading the tune "Pata Pata"
      When I leave the mouse still over the sheet
      Then the arrows beside the sheet fade out

  Rule: Only the board creates and edits setlists

    @member
    Scenario: A member browses setlists read-only
      Given I am logged in as a member
      And there is a setlist "Spring Concert"
      When I navigate to the setlists view
      Then I see the setlist "Spring Concert"
      But I do not see the "New setlist" link

    @member
    Scenario: A member cannot attach a setlist to an event
      Given I am logged in as a member
      And there is a setlist "Spring Concert"
      When I navigate to the event "Town Festival"
      Then I do not see the "Choose setlists" button
