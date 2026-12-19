Feature: Import a MuseScore file

  Most bands write their arrangements in MuseScore. Rather than export a PDF
  per desk by hand, a musician drops the .mscz file on a piece and the app
  makes the parts itself: one PDF per part of the score, each given to an
  instrument of the band.

  A part is sheet music for a desk; a file is what it comes from. Until now
  every part was a PDF uploaded as is. A part made from a MuseScore file says
  which file it comes from, and that file stays on the piece among its other
  files. The parts are made once, when the file is added: they then live on
  their own, and removing the file or editing it in MuseScore leaves them as
  they are. Dropping a new version of the score on the piece is how its
  parts get updated.

  Before anything is saved, the musician sees the parts read from the score,
  each with the instrument guessed for it, and can change the instrument or
  leave a part out. The instrument comes first from the instrument chosen in
  MuseScore; a part renamed to another instrument (a Wagner tuba renamed
  "Trombone") follows its name; a part MuseScore knows nothing about is
  guessed from its name, as a PDF is from its file name. A part with no
  instrument found waits for the musician to pick one. Band habits count: a
  "Wagner tuba in B♭" is how bands write the euphonium, and the small
  percussion (tambourine, cowbell, guiro…) goes to "Percussion".

  MuseScore files from MuseScore 2 onward are read. Reading one takes a few
  seconds and needs a connection. The score's title, composer and duration
  fill in the piece's when these are empty, and never replace what the band
  typed.

  # Changes partitions.feature: a .mscz added to a piece is no longer only an
  # extra file; it is read and its parts are offered. The file itself is still
  # listed under "Other files".

  Background:
    Given there is sheet music in the library

  Rule: A MuseScore file becomes one part per desk

    @member
    Scenario: Add a piece from a MuseScore file
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the file "Asterix.mscz"
      Then the parts read from the score include:
        | part               | instrument         |
        | Clarinette en Si♭  | Clarinet           |
        | Trompette en Si♭ 1 | Trumpet            |
        | Trompette en Si♭ 2 | Trumpet            |
        | Trombone 1         | Trombone           |
        | Euphonium 1        | Euphonium          |
        | Saxophone Baryton  | Baritone saxophone |
        | Sousaphone 1       | Sousaphone         |
        | Batterie           | Drums              |
      When I click the "Create piece" button
      Then the "Trumpet" part is listed under "Parts"
      And the file "Asterix.mscz" is listed under "Other files"

    @member
    Scenario: A part says which file it was made from
      Given I am logged in as a member
      And the piece "Asterix" was made from the file "Asterix.mscz"
      And I navigate to the sheet music page
      When I open the piece "Asterix"
      Then the "Trumpet" part says it was made from "Asterix.mscz"

    @board
    Scenario: Add parts to an existing piece from a MuseScore file
      Given I am logged in as a board member
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      When I edit the piece
      And I attach the file "Caravan.mscz"
      And I keep the parts read from the score
      Then the "Trombone" part is listed under "Parts"

    @member
    Scenario: A score without saved parts still gives one part per instrument
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the file "La fiesta.mscz", which has no parts saved in MuseScore
      Then I see a part read from the score for every instrument of the score

  Rule: The musician checks the parts before they are saved

    @member
    Scenario: Change the instrument of a part
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the file "Asterix.mscz"
      And I give the part "Saxophone Baryton" to "Tenor saxophone"
      And I click the "Create piece" button
      Then the "Tenor saxophone" part is listed under "Parts"

    @member
    Scenario: Leave a part out
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the file "The Horseman.mscz"
      And I leave out the part "Tambourin"
      And I click the "Create piece" button
      Then there is no "Percussion" part

    @member
    Scenario: A part with no instrument found waits for one
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the file "The Widow.mscz"
      Then the part "Strings" has no instrument yet
      And the piece cannot be created until each kept part has an instrument

  Rule: The instrument is guessed the way bands write their scores

    @member
    Scenario: A Wagner tuba is the euphonium
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the file "Wiggle.mscz"
      Then the part "Tuba wagnérien en Si♭" is given to "Euphonium"

    @member
    Scenario: Small percussion goes to percussion
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the file "The Horseman.mscz"
      Then the part "Tambourin" is given to "Percussion"

    @member
    Scenario: A part renamed to another instrument follows its name
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach a MuseScore file with a Wagner tuba part named "Trombone 2"
      Then the part "Trombone 2" is given to "Trombone"

    @member
    Scenario: A part MuseScore does not know is guessed from its name
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach a MuseScore file with an unknown instrument named "Bb Trumpet"
      Then the part "Bb Trumpet" is given to "Trumpet"

    @member
    Scenario: A part holding several staves follows its first one
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the file "Courage.mscz", whose part "Soubassophone" also holds the cowbell
      Then the part "Soubassophone" is given to "Sousaphone"

    @member
    Scenario: A conductor's part goes to the conductor
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the file "Jet Biguine.mscz", which has a part "Conducteur" holding every staff
      Then the part "Conducteur" is given to "Conductor"

  Rule: The score fills in what the piece is missing

    @member
    Scenario: The title, composer and duration come from the score
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the file "Asterix.mscz"
      Then the "Title" field holds "Asterix"
      And the "Composer" field holds "Gallowstreet"
      And the "Duration" field holds "4:29"

    @board
    Scenario: What the band typed is kept
      Given I am logged in as a board member
      And the piece "Caravan" lasts "5:00"
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      When I edit the piece
      And I attach the file "Caravan.mscz"
      And I keep the parts read from the score
      Then the piece lasts "5:00"
      And the piece is still titled "Caravan"

  Rule: Parts made from a file live on their own

    @board
    Scenario: Removing the MuseScore file keeps its parts
      Given I am logged in as a board member
      And the piece "Asterix" was made from the file "Asterix.mscz"
      And I navigate to the sheet music page
      And I open the piece "Asterix"
      When I edit the piece
      And I remove the file "Asterix.mscz"
      And I leave the editor
      Then the "Trumpet" part is listed under "Parts"
      And the "Trumpet" part no longer says which file it was made from

  Rule: A new version of the score updates the parts made from the old one

    Files carry no version of their own: MuseScore keeps no edit count, and
    bands write "V2" in the file name. The app knows which parts came from
    which file, so a score dropped on a piece whose parts came from another
    score replaces them by default. Each new part is matched to an old one by
    its name in the score, else by its instrument when each side has a single
    part for it. Before saving, the musician sees which part replaces which,
    which parts are new, and which old parts will be removed because the new
    score no longer has them; any of these can be kept. The new file takes
    the old one's place among the other files.

    Parts uploaded by hand as PDF are never replaced unless the musician asks
    for it. Adding a score to a piece that exists is editing it, so it is open
    to whoever may edit the piece.

    @board
    Scenario: A new version of the score replaces the parts made from the old one
      Given I am logged in as a board member
      And the piece "Asterix" was made from the file "Asterix V1.mscz"
      And I navigate to the sheet music page
      And I open the piece "Asterix"
      When I edit the piece
      And I attach the file "Asterix V2.mscz"
      Then the part "Trompette en Si♭ 1" replaces the one made from "Asterix V1.mscz"
      When I keep the parts read from the score
      Then the "Trumpet" part says it was made from "Asterix V2.mscz"
      And the file "Asterix V2.mscz" is listed under "Other files"
      But the file "Asterix V1.mscz" is not listed under "Other files"

    @board
    Scenario: A part the new version no longer has is removed unless kept
      Given I am logged in as a board member
      And the piece "Asterix" was made from the file "Asterix V1.mscz", which has a part "Trombone Basse"
      And I navigate to the sheet music page
      And I open the piece "Asterix"
      When I edit the piece
      And I attach the file "Asterix V2.mscz", which has no part "Trombone Basse"
      Then the part "Trombone Basse" will be removed
      When I keep the old part "Trombone Basse"
      And I keep the parts read from the score
      Then the "Bass trombone" part is listed under "Parts"

    @board
    Scenario: Keep the old parts alongside the new ones
      Given I am logged in as a board member
      And the piece "Asterix" was made from the file "Asterix V1.mscz"
      And I navigate to the sheet music page
      And I open the piece "Asterix"
      When I edit the piece
      And I attach the file "Asterix V2.mscz"
      And I choose to keep the old parts too
      And I keep the parts read from the score
      Then the piece has two "Trumpet 1" parts, one from each file

    @board
    Scenario: A part uploaded by hand is only replaced on request
      Given I am logged in as a board member
      And the piece "Pata Pata" has the part file "Pata Pata - Trompette.pdf" for "Trumpet"
      And I navigate to the sheet music page
      And I open the piece "Pata Pata"
      When I edit the piece
      And I attach the file "Pata Pata.mscz"
      Then I am told there is already a "Trumpet" part "Pata Pata - Trompette.pdf"
      And it is not set to be replaced
      When I keep the parts read from the score
      Then the file "Pata Pata - Trompette.pdf" is still a "Trumpet" part

    @board
    Scenario: The same file dropped twice is noticed
      Given I am logged in as a board member
      And the piece "Asterix" was made from the file "Asterix.mscz"
      And I navigate to the sheet music page
      And I open the piece "Asterix"
      When I edit the piece
      And I attach the same file "Asterix.mscz" again
      Then I see the text "This file is already on the piece"

  Rule: A file that cannot be read is said so

    The file is then kept as an extra file of the piece, as before, so nothing
    the musician sent is lost.

    @member
    Scenario: A file too old to be read
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach the MuseScore 1 file "Beethoven_Label_5.mscz"
      Then I see the text "This file comes from MuseScore 1: open it in a recent MuseScore and save it again"
      And the file "Beethoven_Label_5.mscz" is kept among the other files

    @member
    Scenario: A file MuseScore cannot open
      Given I am logged in as a member
      And I navigate to the new piece page
      When I attach a damaged MuseScore file "Broken.mscz"
      Then I see the text "This MuseScore file could not be read"
      And the file "Broken.mscz" is kept among the other files

    @member
    Scenario: Reading a score needs a connection
      Given I am logged in as a member
      And I navigate to the new piece page
      And I am offline
      When I attach the file "Asterix.mscz"
      Then I see the text "Reading a MuseScore file needs a connection"
