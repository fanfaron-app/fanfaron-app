Feature: Event types

  Event types are a fixed, shared set of values (Contract, Busking, Volunteer,
  Rehearsal, Residency, Festival, Inter-band). They are the same for every band
  and cannot be customized. Board members assign one when creating or editing an
  event; the type is shown as a label in the event list and on the event detail
  page, and can be used to filter events.

  Rule: The set of event types is fixed and shared across all bands

    @board
    Scenario: The fixed event types are offered when creating an event
      Given I am logged in as a board member
      And I navigate to the new event page
      Then I see the "Event type" label
      And the event type dropdown contains "Contract"
      And the event type dropdown contains "Rehearsal"
      And the event type dropdown contains "Inter-band"

    @board
    Scenario Outline: The event type list leaves no blank under its last type
      Given I am logged in as a board member
      And the window is <size>
      And I navigate to the new event page
      When I open the event type dropdown
      Then the event type list ends at its bottom edge

      Examples:
        | size     |
        | expanded |
        | compact  |

  Rule: Board members assign an event type when creating or editing

    @board
    Scenario: Create an event with a type
      Given I am logged in as a board member
      And I navigate to the new event page
      When I fill in "name" with "Typed Event"
      And I fill in "start date" with "2027-07-01T20:00"
      And I select "Rehearsal" in the event type dropdown
      And I click the "Create event" button
      Then I see the heading "Typed Event"
      And I see the text "Rehearsal"

    @board
    Scenario: Change event type when editing
      Given I am logged in as a board member
      And there is an event "Typed Event"
      And I navigate to the events page
      When I open the event "Typed Event"
      And I click the "Edit" link
      And I select "Contract" in the event type dropdown
      And I leave the editor
      Then I see the text "Contract"

    @board
    Scenario: Remove event type when editing
      Given I am logged in as a board member
      And there is an event "Typed Event"
      And I navigate to the events page
      When I open the event "Typed Event"
      And I click the "Edit" link
      And I select the empty option in the event type dropdown
      And I leave the editor
      Then the event "Typed Event" has no type
      When I reload the page
      Then the event "Typed Event" has no type
