Feature: Aggregated setlists

  The all-bands sheet music view mirrors a single band: the same Pieces and
  Setlists tabs, a setlist directory that spans every band I belong to with each
  row tagged by its band, and setlist details that open beside the directory.
  Reading a tune from a setlist keeps the shared order and stays within the
  all-bands scope. Creating a setlist offers only the bands where I sit on the
  board.

  Background:
    Given there is a setlist "Street Parade" with tunes "Caravan, Nostalgia" in band A
    And there is a setlist "Winter Tour" in band B
    And I am logged in as a board member
    And I navigate to the all-bands sheet music page

  Rule: The directory spans every band I belong to

    Scenario: The setlists tab gathers the setlists of every band
      When I open the "Setlists" library tab
      Then I see the setlist row "Street Parade" from "Test Fanfare"
      And I see the setlist row "Winter Tour" from "Band B"

    Scenario: A search looks through every band
      When I open the "Setlists" library tab
      And I search for the setlist "winter"
      Then I see the setlist row "Winter Tour" from "Band B"
      And the setlist "Street Parade" is not in the list

  Rule: A setlist opens beside the aggregated directory

    Scenario: Playing a setlist reads its first tune in the shared order
      When I open the "Setlists" library tab
      And I play the setlist row "Street Parade"
      Then I am reading the tune "Caravan"
      And I am reading full-screen
      And the setlist reads "Caravan" then "Nostalgia"
      And the reading links stay within the all-bands scope

    Scenario: The back link returns to the aggregated directory
      When I open the "Setlists" library tab
      And I open the setlist row "Street Parade"
      And I follow the back link
      Then I am on the "all-bands setlists" page

  Rule: Only board members create setlists, and only for their bands

    Scenario: The band picker offers only the bands where I sit on the board
      When I open the "Setlists" library tab
      And I start creating a setlist
      Then I can pick the band "Test Fanfare"
      But I cannot pick the band "Band B"
