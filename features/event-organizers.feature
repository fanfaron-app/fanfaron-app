Feature: Event organizers

  Board members can designate organizers for an event. The event
  creator is pre-selected by default. Organizers are displayed on the
  event detail page with their avatar and a clickable name linking to
  email or SMS.

  Organizing an event carries the right to edit it, off the board too. That
  right stops at the event itself: naming its organizers stays with the board,
  or the permission would spread on its own, and so does deleting it.

  @board
  Scenario: Creator is pre-selected as organizer when creating an event
    Given I am logged in as a board member
    And I navigate to the new event page
    Then my name is selected in the organizers list

  @board
  Scenario: Create an event with a specific organizer
    Given I am logged in as a board member
    And I navigate to the new event page
    When I fill in "name" with "Organizer Test Event"
    And I fill in "start date" with "2027-08-01T20:00"
    And I click the "Create event" button
    Then I see the heading "Organizer Test Event"
    And I see the organizer "Existing User"
    And the organizers are labelled "Organizer"

  @member
  Scenario: An organizer off the board edits their event
    Given there is an event "Gig I Run" that a plain member organizes
    And I am logged in as a member
    And I navigate to the events page
    When I open the event "Gig I Run"
    And I click the "Edit" link
    Then I see the heading "Edit event"
    When I fill in "Private notes" with "Stage door on the left"
    And I leave the editor
    Then I see the text "Stage door on the left"

  @member
  Scenario: An organizer off the board edits their event from a phone
    Given the window is compact
    And there is an event "Gig I Run" that a plain member organizes
    And I am logged in as a member
    And I navigate to the events page
    When I open the event "Gig I Run"
    And I click the "Edit" link
    Then I see the heading "Edit event"

  @member @guest
  Scenario: An organizer set aside as a guest stops editing their event
    Given there is an event "Gig I Ran" that a plain member organizes
    And "Regular Member" is a guest of the band
    And I am logged in as a member
    And I navigate to the events page
    When I open the event "Gig I Ran"
    Then I do not see the "Edit" link

  @member
  Scenario: An organizer off the board cannot name organizers nor delete
    Given there is an event "Gig I Run Too" that a plain member organizes
    And I am logged in as a member
    And I navigate to the events page
    When I open the event "Gig I Run Too"
    And I click the "Edit" link
    Then I see the heading "Edit event"
    And I do not see the "Delete event" button
    And I do not see the organizers picker

  @member
  Scenario: A plain member cannot reach the edit page
    Given there is an event "Gig I Do Not Run"
    And I am logged in as a member
    And I navigate to the events page
    When I open the event "Gig I Do Not Run"
    Then I do not see the "Edit" link

  @board
  Scenario: Change organizers when editing an event
    Given I am logged in as a board member
    And there is an event "Organizer Test Event" that I organize
    And I navigate to the events page
    When I open the event "Organizer Test Event"
    And I click the "Edit" link
    And I remove my name from the organizers list
    And I leave the editor
    Then the event "Organizer Test Event" is not organized by "Existing User"
    When I reload the page
    Then the event "Organizer Test Event" is not organized by "Existing User"
