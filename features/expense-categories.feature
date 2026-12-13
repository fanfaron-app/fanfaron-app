Feature: Expense categories

  A claim says what kind of expense it is: travel, a meal, a toll. The board
  sets the band's categories, each with the share of a claim it usually
  reimburses. That share only starts the reimbursed amount: the board still
  adjusts it, in euros or as a share, before settling the claim.

  A category takes the place of the description: the form asks for the
  category and optional details, and a claim reads as its category. The
  descriptions of the claims filed before are gone.

  Rule: The board sets the band's categories and their usual share

    The share is a whole percentage, from 0 to 100. A new band starts with two
    categories reimbursed in full, travel and drinks and food, named in the
    language of whoever created the band; the board renames, adds and removes
    categories. Every member can read them.

    @board
    Scenario: A new band starts with travel and drinks and food
      Given my language is English
      And I am logged in as a board member
      When I open the band creation page
      And I fill in "Band name" with "Fresh Brass Band"
      And I choose "Trumpet" as my instrument
      And I click the "Create band" button
      Then I am on the "member invitation" page
      When I open the expense-categories page for the current band
      Then I see the category "Travel" at "100%"
      And I see the category "Drinks and food" at "100%"

    @board
    Scenario: The board adds a category with the share it reimburses
      Given I am logged in as a board member
      And I open the expense-categories settings page
      When I add the category "Meals" at "50%"
      Then I see the category "Meals" at "50%"

    @board
    Scenario: The board changes the share of a category
      Given the band has the category "Meals" at "50%"
      And I am logged in as a board member
      And I open the expense-categories settings page
      When I change the share of the category "Meals" to "75%"
      Then I see the category "Meals" at "75%"

    @board
    Scenario: Removing a category leaves its claims without one
      Given there is a pending claim "Lunch" of "25.00" in the category "Meals" at "50%"
      And I am logged in as a board member
      And I open the expense-categories settings page
      When I remove the category "Meals"
      And I navigate to the expenses page
      And I open the musician "Existing User"
      Then the claim "Lunch" reads "No category"

    @member
    Scenario: Only the board sets the categories
      Given the band has the category "Travel" at "100%"
      And I am logged in as a member
      When I open the expense-categories settings page
      Then I see the category "Travel" at "100%"
      And I do not see the "New category" link

  Rule: A claim says what kind of expense it is

    @member
    Scenario: A member files a claim under a category
      Given there is an event "Summer Parade"
      And the band has the category "Travel" at "100%"
      And I am logged in as a member
      And I navigate to the new expense page
      When I select an event for the claim
      And I pick the category "Travel"
      And I fill in "Amount (€)" with "38.40"
      And I fill in "Details" with "Toll and fuel"
      And I click the "Submit claim" button
      And I view the claim just submitted
      Then I see the heading "Travel"
      And I see the text "Toll and fuel"

    @member
    Scenario: A claim may have no category
      Given there is an event "Summer Parade"
      And I am logged in as a member
      And I navigate to the new expense page
      When I select an event for the claim
      And I fill in "Amount (€)" with "12.00"
      And I click the "Submit claim" button
      And I view the claim just submitted
      Then I see the heading "No category"

  Rule: Reimbursing starts from the category's share

    The reimbursed amount starts at the claim's amount times the share of its
    category, to the cent; a claim without a category starts at its full
    amount. The share in force when the board settles the claim is the one
    used.

    @board
    Scenario: The reimbursed amount starts at the category's share
      Given there is a pending claim "Lunch" of "25.00" in the category "Meals" at "50%"
      And I am logged in as a board member
      And I navigate to the expenses page
      When I open the musician "Existing User"
      And I open the claim "Lunch"
      Then the amount to reimburse reads "€12.50"

    @board
    Scenario: The board settles a third of a shared car's fuel
      Given there is a pending claim "Fuel" of "38.40" in the category "Travel" at "100%"
      And I am logged in as a board member
      And I navigate to the expenses page
      When I open the musician "Existing User"
      And I open the claim "Fuel"
      And I adjust the amount to reimburse to "⅓"
      And I settle the open claim
      Then the claim "Fuel" reads "€12.80"

    @board
    Scenario: The board sets the share and the amount follows
      Given there is a pending claim "Lunch" of "25.00" in the category "Meals" at "50%"
      And I am logged in as a board member
      And I navigate to the expenses page
      When I open the musician "Existing User"
      And I open the claim "Lunch"
      And I adjust the share to reimburse to "80"
      Then the amount to reimburse reads "€20.00"

    @board
    Scenario: The board goes back to the category's share
      Given there is a pending claim "Lunch" of "25.00" in the category "Meals" at "50%"
      And I am logged in as a board member
      And I navigate to the expenses page
      When I open the musician "Existing User"
      And I open the claim "Lunch"
      And I adjust the amount to reimburse to "Full"
      And I go back to the category's share
      Then the amount to reimburse reads "€12.50"
