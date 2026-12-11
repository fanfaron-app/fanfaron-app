Feature: Multi-date events (V2)

  Events can propose multiple date options for musicians to vote on.

  Scenario: Create event with multiple date proposals
    Given a board member creates a new event
    When they add 3 proposed dates
    Then musicians see all date options

  Scenario: Musicians vote on preferred dates
    Given an event with multiple proposed dates
    When a musician marks their availability per date
    Then the board sees a summary of votes

  Scenario: Board selects the final date
    Given an event with votes from musicians
    When the board selects the final date
    Then the event is confirmed with that date
    And musicians are notified of the chosen date
