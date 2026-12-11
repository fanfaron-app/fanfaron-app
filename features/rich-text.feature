Feature: Rich text fields

  Long text fields (event notes, announcements, piece notes, expense comments,
  the board's note on a claim) take Markdown. A toolbar writes the marks for the
  author. Typing "#" cites a piece, a setlist or an event of the band, and typing
  "@" cites a musician. A cited item shows as a pill that leads to its page; a
  cited musician's pill opens their card. Citing someone does not notify them.
  The board's note on a claim cites nothing: it is about money owed to one
  musician, not about the band's repertoire.

  Typing ":" and a word inserts an emoji, in every long text field. Few people
  know the name of the emoji they look for, so the list always ends with a row
  that opens the picker on all of them. On a wide screen, a button of the
  toolbar also opens the picker. On a phone, the keyboard has its own emoji
  key, so the toolbar has no such button, and the picker opens in a sheet in
  place of the keyboard.

  Rule: The toolbar writes the Markdown marks

    @board
    Scenario Outline: Format the selected words
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I fill in "Content" with "See you Thursday"
      And I select "Thursday" in "Content"
      And I click the "<button>" button
      Then the "Content" field contains "See you <marked>"

      Examples:
        | button | marked         |
        | Bold   | **Thursday**   |
        | Italic | *Thursday*     |

    @board
    Scenario: Turn lines into a list
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I type "Lean on\nDanza Kuduro" in "Content"
      And I select all the text in "Content"
      And I click the "List" button
      Then the "Content" field contains "- Lean on\n- Danza Kuduro"

    @board
    Scenario: Make the selected words a link
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I fill in "Content" with "Read the program"
      And I select "program" in "Content"
      And I click the "Link" button
      And I type "https://example.org"
      Then the "Content" field contains "Read the [program](https://example.org)"

    @board
    Scenario: Format with a keyboard shortcut
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I fill in "Content" with "See you Thursday"
      And I select "Thursday" in "Content"
      And I press "Control+b"
      Then the "Content" field contains "See you **Thursday**"

  Rule: Typing "#" cites a piece, a setlist or an event

    @board
    Scenario: Cite a piece
      Given I am logged in as a board member
      And there is a piece "Seven Nation Army"
      And I navigate to the new announcement page
      When I type "We start with #seven" in "Content"
      Then I see the suggestion "Seven Nation Army" under "Pieces"
      When I pick the suggestion "Seven Nation Army"
      Then the "Content" field contains a link to the piece "Seven Nation Army"

    @board
    Scenario: Cite a setlist from its button
      Given I am logged in as a board member
      And there is a setlist "Street set"
      And there is a piece "Street fighter"
      And I navigate to the new announcement page
      When I click the "Setlists" button
      And I type "street"
      Then I see the suggestion "Street set" under "Setlists"
      And I do not see the "Pieces" suggestions
      When I pick the suggestion "Street set"
      Then the "Content" field contains a link to the setlist "Street set"

    @board
    Scenario: Cite an upcoming event
      Given I am logged in as a board member
      And there is an event "Bordeaux carnival" tomorrow
      And I navigate to the new announcement page
      When I type "Get ready for #bord" in "Content"
      And I pick the suggestion "Bordeaux carnival"
      Then the "Content" field contains a link to the event "Bordeaux carnival"

    @board
    Scenario: Escape keeps the typed text
      Given I am logged in as a board member
      And there is a piece "Seven Nation Army"
      And I navigate to the new announcement page
      When I type "Bring #seven" in "Content"
      And I press "Escape"
      Then I do not see the suggestions
      And the "Content" field contains "Bring #seven"

    @board
    Scenario: A heading opens no suggestions
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I type "# Program" in "Content"
      Then I do not see the suggestions

  Rule: Typing "@" cites a musician

    @board
    Scenario: Cite a musician
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I type "Thanks @exist" in "Content"
      Then I see the suggestion "Existing User" under "Musicians"
      When I pick the suggestion "Existing User"
      Then the "Content" field contains a link to the member "Existing User"

    @board
    Scenario: A second click on a button takes its "#" back
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I type "See" in "Content"
      And I click the "Pieces" button
      Then the "Content" field contains "See #"
      When I click the "Pieces" button
      Then the "Content" field contains "See"

    @board
    Scenario: Cite a musician from their button
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I click the "Musicians" button
      And I type "exist"
      And I pick the suggestion "Existing User"
      Then the "Content" field contains a link to the member "Existing User"

    @board
    Scenario: An email address opens no suggestions
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I type "Write to existing@example.org" in "Content"
      Then I do not see the suggestions

  Rule: Typing ":" inserts an emoji by its name

    @board
    Scenario: Insert an emoji by its name
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I type "Bring your :trump" in "Content"
      Then I see the suggestion "trumpet" under "Emojis"
      When I pick the suggestion "trumpet"
      Then the "Content" field contains "Bring your 🎺"

    @board
    Scenario: A time opens no emoji list
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I type "Meet at 18:30" in "Content"
      Then I do not see the suggestions

    # A smiley such as ":D" opens the list too, and so does a word that finds
    # no emoji. Nothing is highlighted then, so Enter at the end of the line
    # still goes to the next one.
    @board
    Scenario Outline: Enter after a word that may not be an emoji ends the line
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I type "See you <text>" in "Content"
      Then I see the suggestion "All emojis" under "Emojis"
      When I press "Enter"
      Then the "Content" field contains "See you <text>\n"

      Examples:
        | text  |
        | :D    |
        | :zzqx |

    @board
    Scenario: A field without citations still offers emojis
      Given I am logged in as a board member
      And there are pending expense claims
      And I navigate to the expenses page
      When I open the musician "Existing User"
      And I open the claim "Toll"
      And I type "Thanks :trump" in "Note to the musician"
      Then I see the suggestion "trumpet" under "Emojis"

  Rule: The list of emojis leads to all of them

    @board
    Scenario: Look further than the list
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I type "Bring your :trump" in "Content"
      And I pick the suggestion "All emojis"
      Then the emoji picker searches for "trump"
      When I pick the emoji "🎺"
      Then the "Content" field contains "Bring your 🎺"

    @board
    Scenario: A word that finds no emoji still leads to all of them
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I type "Bravo :zzqx" in "Content"
      Then I see the suggestion "All emojis" under "Emojis"
      When I pick the suggestion "All emojis"
      Then the emoji picker searches for ""

    @board
    Scenario: On a phone, all the emojis open in a sheet
      Given the window is compact
      And I am logged in as a board member
      And I navigate to the new announcement page
      When I type "Bravo :zzqx" in "Content"
      And I pick the suggestion "All emojis"
      And I pick the emoji "😀"
      Then the "Content" field contains "Bravo 😀"
      And I do not see the emoji picker
      When I press "Control+z"
      Then the "Content" field contains "Bravo :zzqx"

  Rule: On a wide screen, the toolbar opens an emoji picker

    @board
    Scenario: Pick an emoji from the toolbar
      Given I am logged in as a board member
      And I navigate to the new announcement page
      When I type "Well played " in "Content"
      And I click the "Emoji" button
      And I search the emoji picker for "trumpet"
      And I pick the emoji "🎺"
      Then the "Content" field contains "Well played 🎺"

  Rule: A cited item shows as a pill

    @board
    Scenario: The pill leads to the cited page
      Given I am logged in as a board member
      And there is a piece "Seven Nation Army"
      And there is an announcement "Thursday program" citing the piece "Seven Nation Army"
      And I navigate to the announcements page
      When I open the announcement "Thursday program"
      And I click the pill "Seven Nation Army"
      Then I see the heading "Seven Nation Army"

    @board
    Scenario: The pill of a musician opens their card
      Given I am logged in as a board member
      And there is an announcement "Thanks to the crew" citing the musician "Existing User"
      And I navigate to the announcements page
      When I open the announcement "Thanks to the crew"
      And I click the pill "Existing User"
      Then I see the card of "Existing User"

    @board
    Scenario: A link to another site stays a plain link
      Given I am logged in as a board member
      And there is an announcement "Reading list" that reads "Read [the program](https://example.org)"
      And I navigate to the announcements page
      When I open the announcement "Reading list"
      Then I see the "the program" link
      And I do not see the pill "the program"

  Rule: Every long text field has the toolbar

    @board
    Scenario Outline: The toolbar is on each long text field
      Given I am logged in as a board member
      And I navigate to the <page>
      Then the "<field>" field has the formatting toolbar

      Examples:
        | page             | field         |
        | new event page   | Notes         |
        | new event page   | Private notes |
        | new piece page   | Notes         |
        | new expense page | Details       |

    @board
    Scenario: The note to the musician has the toolbar, without citations
      Given I am logged in as a board member
      And there are pending expense claims
      And I navigate to the expenses page
      When I open the musician "Existing User"
      And I open the claim "Toll"
      Then the "Note to the musician" field has the formatting toolbar
      And the "Note to the musician" field offers no citations
