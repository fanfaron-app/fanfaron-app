@playability
Feature: Playability

  The system calculates a playability status for each event based on
  musician responses and instrument section (pupitre) requirements.

  Bands that never count heads turn the whole thing off from the band's
  features settings, under "Events".

  Rule: Each instrument section shows a colored indicator

    Green when the minimum is met, yellow when maybe responses
    could fill the gap, red when the section cannot be covered.

    @board
    Scenario: Green indicator when an instrument section minimum is met
      Given I am logged in as a board member
      And an event exists with instrument minimums configured
      And enough musicians have responded "Present" to meet all minimums
      When I navigate to the event detail
      Then each instrument section shows a green indicator

    @board
    Scenario: Yellow indicator when maybe responses could fill the gap
      Given I am logged in as a board member
      And an event exists with instrument minimums configured
      And one section has fewer present than required but enough maybe to cover
      When I navigate to the event detail
      Then that instrument section shows a yellow indicator

    @board
    Scenario: Red indicator when a section cannot be covered
      Given I am logged in as a board member
      And an event exists with instrument minimums configured
      And one section has fewer present plus maybe than required
      When I navigate to the event detail
      Then that instrument section shows a red indicator

  Rule: Section counts are displayed

    @board
    Scenario: Present and maybe counts are displayed per section
      Given I am logged in as a board member
      And an event exists with instrument minimums configured
      And musicians have responded
      When I navigate to the event detail
      And I open the musician list
      And I choose the "Sections" view
      Then each instrument section shows "present/minimum" counts
      And sections with maybe responses show the maybe count

  Rule: Playability updates in real time

    @board
    Scenario: Playability updates when a musician responds
      Given I am logged in as a board member
      And an event with a red instrument section
      When a musician from that section responds "Present"
      Then the instrument section indicator updates accordingly

  Rule: A band can turn playability off

    The indicators, the counts and the per-section minimums go together: a
    band that disabled them sees responses grouped by instrument and nothing
    more. The minimums already set stay stored, ready for a change of mind.
    Flipping the switch takes effect on the spot, with no reload needed.

    @board
    Scenario: No indicator on the event detail
      Given playability is disabled for my band
      And I am logged in as a board member
      And an event exists with instrument minimums configured
      And enough musicians have responded "Present" to meet all minimums
      When I navigate to the event detail
      Then no instrument section shows an indicator

    @board
    Scenario: Turning it off updates an event visited beforehand
      Given I am logged in as a board member
      And an event exists with instrument minimums configured
      And enough musicians have responded "Present" to meet all minimums
      And I navigate to the event detail
      When I click the "Settings" link
      And I open my band in the settings menu
      And I click the "Features" link
      And I turn the "Lineup requirements" section off
      And I click the "Events" link
      And I open the event "Playability Test"
      Then no instrument section shows an indicator

    @board
    Scenario: No minimum to set on the instruments page
      Given an event exists with instrument minimums configured
      And playability is disabled for my band
      And I am logged in as a board member
      When I navigate to the instruments page
      Then I see the text "Trumpet"
      And I do not see the text "min. 2"
      And I do not see the "Edit" link
