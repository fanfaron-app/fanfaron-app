@expenses-aggregated
Feature: Aggregated expense reimbursement

  The all-bands expenses view mirrors a single band: the same two tabs, the
  directories by musician and by event, and the same landing on the first of
  them. The two directories only cover the bands where I sit on the board, and
  each row is tagged with its band. In a band where I am a plain member, the
  musician directory still lists my own row once I have claimed something
  there, after the rows I can act on, so that my claims stay reachable from
  this view. The event directory does not list that band. Drilling into a claim, a musician, or an
  event stays within the all-bands scope — the detail opens beside the
  aggregated directory and the back link returns to the same tab.

  Background:
    Given there are pending expense claims in both bands
    And I am logged in as a board member

  Rule: The aggregated view mirrors a single band

    Scenario: The all-bands expenses view offers the same two tabs
      Given I navigate to the all-bands expenses page
      Then I am on the "all-bands expenses by musician" page
      And I see the "By musician" tab
      And I see the "By event" tab

  Rule: The directories cover the bands where I sit on the board, and my own row elsewhere

    Scenario: A band where I am a plain member only shows my own row
      Given I navigate to the all-bands expenses page
      When I switch to the "By musician" view
      Then I see a musician row from "Test Fanfare"
      But the only musician row from "Band B" is mine

    Scenario: My own row opens my claims, read only
      Given I navigate to the all-bands expenses page
      When I switch to the "By musician" view
      And I open my musician row from "Band B"
      Then I see the text "Gas"
      And I cannot settle the claims

    Scenario: Each row is tagged with its band
      Given I sit on the board of both bands
      And I navigate to the all-bands expenses page
      When I switch to the "By musician" view
      Then I see a musician row from "Test Fanfare"
      And I see a musician row from "Band B"
      When I switch to the "By event" view
      Then I see an event row from "Test Fanfare"
      And I see an event row from "Band B"

  Rule: Drilling in stays within the all-bands scope

    Scenario: Opening a musician keeps the aggregated directory beside it
      Given I navigate to the all-bands expenses page
      When I switch to the "By musician" view
      And I open the first musician
      Then I am on the "all-bands expenses for one musician" page
      When I follow the back link
      Then I am on the "all-bands expenses by musician" page

    Scenario: Opening an event keeps the aggregated directory beside it
      Given I navigate to the all-bands expenses page
      When I switch to the "By event" view
      And I open the first event
      Then I am on the "all-bands expenses for one event" page
      When I follow the back link
      Then I am on the "all-bands expenses by event" page
