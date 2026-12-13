Feature: Instruments

  Board members pick the fanfare's instruments from a fixed catalog: they are
  its line-up. Regular members can view instruments. An instrument taken off
  the line-up keeps its parts, which stay readable.

  Rule: Board members manage instruments

    @board
    Scenario: Default instruments are listed
      Given I am logged in as a board member
      And I navigate to the instruments page
      Then I see the text "Trumpet"
      And I see the text "Trombone"

    @board
    Scenario: Add an instrument from the catalog
      Given I am logged in as a board member
      And I navigate to the instruments page
      When I click the "Add instrument" link
      And I select the instrument "Clarinet"
      And I click the "Add" button
      Then I see the text "Clarinet"
      And I see the text "0 musicians"

    @board
    Scenario: Add an instrument with minimum required
      Given I am logged in as a board member
      And I navigate to the instruments page
      When I click the "Add instrument" link
      And I select the instrument "Banjo"
      And I fill in "Optional" with "2"
      And I click the "Add" button
      Then I see the text "Banjo"
      And I see the text "min. 2"

    @board
    Scenario: Edit a section's minimum
      Given I am logged in as a board member
      And I navigate to the instruments page
      When I click "Edit" for instrument "Tuba"
      And I fill in "Min. required" with "3"
      And I click the "Save" button
      Then I see the text "min. 3"

    @board
    Scenario: Delete an instrument
      Given I am logged in as a board member
      And I navigate to the instruments page
      When I click the "Add instrument" link
      And I select the instrument "Euphonium"
      And I click the "Add" button
      Then I see the text "Euphonium"
      When I click "Delete" for instrument "Euphonium"
      And I confirm the dialog
      Then I do not see the text "Euphonium"

    @board
    Scenario: Removing an instrument keeps its parts
      Given I am logged in as a board member
      And there is sheet music in the library
      And the piece "Caravan" has a part for "Tuba"
      And I navigate to the instruments page
      When I click "Delete" for instrument "Tuba"
      And I confirm the dialog
      Then I do not see the text "Tuba"
      When I navigate to the sheet music page
      And I open the piece "Caravan"
      Then the "Tuba" part is listed under "Parts"

    @board
    Scenario: The last instrument stays
      Everyone plays: a band keeps at least one instrument.

      Given I am logged in as a board member
      And the band plays only the trumpet
      And I navigate to the instruments page
      Then I see the text "Trumpet"
      And I do not see the "Delete" button

  Rule: Regular members can view but not manage instruments

    @member
    Scenario: Member sees instruments but not management controls
      Given I am logged in as a member
      And I navigate to the instruments page
      Then I see the heading "Instruments"
      And I see the text "Trumpet"
      And I do not see the "Add instrument" link
      And I do not see the "Edit" button
      And I do not see the "Delete" button
