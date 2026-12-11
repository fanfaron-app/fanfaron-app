Feature: Contracts (V2)

  Board members can manage performance contracts with event organizers.

  Scenario: Create a contract from a template
    Given a board member navigates to the contract section of an event
    When they select a contract template
    Then a pre-filled contract is generated

  Scenario: Generate PDF contract
    Given a filled-in contract for an event
    When the board member clicks "Generate PDF"
    Then a PDF is downloaded with the contract details

  Scenario: Upload signed contract
    Given a generated contract for an event
    When the board member uploads a signed scan
    Then the signed contract is attached to the event
