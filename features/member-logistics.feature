@member-logistics
Feature: Garment sizes and diets

  Musicians record, once for all their bands, the size they wear and what they
  eat. The board reads it to order the band's clothing; an event's organizers
  read the diets to announce the meals. Nobody else reads either, and leaving a
  field empty is how somebody declines to answer. Tapping the chosen cut or diet
  again clears it.

  Rule: Each musician answers on their own profile

    Scenario: Recording a size and a diet
      Given I am logged in as a board member
      And I navigate to my practical details
      When I choose "Fitted cut" for "Garment cut"
      And I pick the size "L"
      And I choose "Vegan" for "Diet"
      And I reload the page
      Then "Fitted cut" is chosen for "Garment cut"
      And the "Garment size" combobox reads "L"
      And "Vegan" is chosen for "Diet"

    Scenario: Taking an answer back
      Given "Existing User" eats vegan
      And I am logged in as a board member
      And I navigate to my practical details
      When I choose "Vegan" again for "Diet"
      And I reload the page
      Then nothing is chosen for "Diet"

  Rule: Only the board reads another musician's answers

    @board
    Scenario: The board reads what to order and what to cook
      Given "Existing User" wears the fitted cut in size L
      And "Existing User" eats vegan
      And I am logged in as a board member
      And I navigate to the musicians page
      When I open the musician detail for "Existing User"
      Then I see the text "Fitted cut · L"
      And I see the text "Vegan"

    @member
    Scenario: Another musician of the band reads nothing of it
      Given "Existing User" wears the fitted cut in size L
      And "Existing User" eats vegan
      And I am logged in as a member
      And I navigate to the musicians page
      When I open the musician detail for "Existing User"
      Then I do not see the text "Fitted cut · L"

  Rule: The board counts the garments it has to order

    @board
    Scenario: The roster summary counts by cut and size
      Given "Existing User" wears the fitted cut in size L
      And I am logged in as a board member
      And I navigate to the musicians page
      When I click the "Roster summary" button
      Then I see the heading "Roster summary"
      And I see the text "Fitted cut"
      # Whoever never answered is counted too: without that line the board
      # orders one shirt per answer and comes up short.
      And I see the text "Not specified"

  Rule: An event's organizers count the meals

    Most events have no meal: the board turns "Meal provided" on where there
    is one, and it is off for every other event. Where there is a meal, the
    event's musician list has a Meals view for whoever runs the event. It
    counts the meals by diet, with the musicians who come for sure apart from
    those who may come. Nobody else counts: a musician who is absent or has not
    answered eats nothing there. "Not specified" stays in the counts, so the
    organizer knows whom to ask. A musician who comes reads that a meal is
    provided, and gives their diet from the event; it is the one of their
    profile, for every meal.

    @member
    Scenario: An organizer off the board reads the meal counts
      Given "Existing User" eats vegan
      And there is an event "Vegan Picnic" that a plain member organizes
      And "Vegan Picnic" provides a meal
      And "Existing User" is going to "Vegan Picnic"
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Vegan Picnic"
      And I open the musician list
      And I choose the "Meals" view
      Then the meal count for "Vegan" is 1

    @member
    Scenario: A musician who does not come is not counted
      Given "Existing User" eats vegan
      And there is an event "Rainy Picnic" that a plain member organizes
      And "Rainy Picnic" provides a meal
      And "Existing User" has answered "ABSENT" to "Rainy Picnic"
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Rainy Picnic"
      And I open the musician list
      And I choose the "Meals" view
      Then the meal count for "Vegan" is 0

    @member
    Scenario: The event shows the meal total to its organizers
      Given "Existing User" eats vegan
      And there is an event "Vegan Picnic" that a plain member organizes
      And "Vegan Picnic" provides a meal
      And "Existing User" is going to "Vegan Picnic"
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Vegan Picnic"
      Then the attendance summary counts 1 meal

    @member
    Scenario: A musician who does not run the event is offered nothing
      Given there is an event "Someone Else's Gig"
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Someone Else's Gig"
      And I open the musician list
      Then the musician list offers no "Meals" view

    @member
    Scenario: An event without a meal counts none
      Given there is an event "Rehearsal Without Food" that a plain member organizes
      And "Existing User" is going to "Rehearsal Without Food"
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Rehearsal Without Food"
      Then the event shows no meal

    @member
    Scenario: A musician gives their diet from an event with a meal
      Given "Regular Member" has given no diet
      And there is an event "Christmas Dinner"
      And "Christmas Dinner" provides a meal
      And "Regular Member" is going to "Christmas Dinner"
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Christmas Dinner"
      Then my meal row asks for my diet
      When I give my diet as "Vegan"
      Then my meal row says "Vegan"

    @board
    Scenario: The board turns the meal on from the edit page
      Given I am logged in as a board member
      And there is an event "Gig With A Buffet"
      And I navigate to the events page
      When I open the event "Gig With A Buffet"
      And I click the "Edit" link
      And I switch on "Meal provided"
      Then the "Meal provided" switch is on
      When I leave the editor
      And I reload the page
      Then the attendance summary counts 0 meal
