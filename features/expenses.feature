Feature: Expense reimbursement

  Members submit expense claims, for an event or for a purchase outside any
  event, and follow their own reimbursement history. Board members settle
  claims — the reimbursement itself is a manual bank transfer made outside the
  app; the app only records what was decided.
  Settling a claim records what the band pays back, from nothing to all of it,
  with a note the musician reads if the board leaves one. A claim settled at
  nothing is settled all the same: there is no separate refusal. A member
  reads their own claims as one list; the board reads everybody's through two
  directories, by musician and by event, each saying what is left to decide. A
  board member is also a musician and may process their own claims. The board
  may give a claim to another musician, even once settled: the musician it now
  belongs to reads that it was settled, and the one it was taken from no longer
  does. Leaving the band settles nothing, so what is owed to somebody who left
  stays in sight.

  Background:
    Given there are pending expense claims

  Rule: A musician manages their own claims

    @member
    Scenario: Submit an expense claim
      Given I am logged in as a member
      And I navigate to the new expense page
      When I select an event for the claim
      And I fill in "Details" with "Snacks"
      And I fill in "Amount (€)" with "12.50"
      And I click the "Submit claim" button
      And I view the claim just submitted
      Then I see the text "Snacks"

    @member
    Scenario: Cancel a pending claim
      Given I am logged in as a member
      And I have a pending claim "Snacks"
      And I navigate to the expenses page
      When I open the claim "Snacks"
      And I cancel the open claim
      Then I do not see the text "Snacks"

    @member
    Scenario: An event with none of my claims offers to file one
      Given there is an event "Quiet Gig"
      And I am logged in as a member
      When I open the claims of the event "Quiet Gig"
      Then I see the text "You have not filed any expense for this event."
      And the empty page offers a claim for this event

    @member
    Scenario: Filing a claim returns to the page that opened the form
      Given there is an event "Quiet Gig"
      And I am logged in as a member
      And I open the claims of the event "Quiet Gig"
      When I start a claim from the empty page
      And I fill in "Details" with "Snacks"
      And I fill in "Amount (€)" with "12.50"
      And I click the "Submit claim" button
      Then I am back on the claims of the event "Quiet Gig"
      And I see the text "Snacks"
      And going back does not reopen the claim form

  Rule: The board processes claims from the directories

    The board has no flat list of its own: the section opens on the by-musician
    directory, because a reimbursement is paid to a person.

    @board
    Scenario: The board opens on the by-musician directory
      Given I am logged in as a board member
      And I navigate to the expenses page
      Then I am on the "expenses by musician" page

    @board
    Scenario: Settle a claim
      Given I am logged in as a board member
      And I navigate to the expenses page
      When I open the musician "Existing User"
      And I open the claim "Gas"
      And I settle the open claim
      Then the claim "Gas" reads "Reimbursed"

    @board
    Scenario: Submit a claim for another musician
      Given I am logged in as a board member
      And I navigate to the new expense page
      When I select an event for the claim
      And I pay the claim back to "Regular Member"
      And I fill in "Details" with "Parking"
      And I fill in "Amount (€)" with "8.00"
      And I click the "Submit claim" button
      And I view the claim just submitted
      Then I see the text "Regular Member"

    @board
    Scenario: Give a pending claim to another musician
      Given I am logged in as a board member
      And I navigate to the expenses page
      When I open the musician "Existing User"
      And I open the claim "Gas"
      And I click the "Edit" link
      And I pay the claim back to "Regular Member"
      And I click the "Save" button
      Then I am on the "expense claim" page
      When I navigate to the expenses page
      And I open the musician "Regular Member"
      Then I see the text "Gas"
      When I navigate to the expenses page
      And I open the musician "Existing User"
      Then I see the text "Toll"
      And I do not see the text "Gas"

    @board
    Scenario: Settle a claim for nothing, with a note to the musician
      Given I am logged in as a board member
      And I navigate to the expenses page
      When I open the musician "Existing User"
      And I open the claim "Toll"
      And I settle the open claim for nothing with the note "Out of policy"
      Then the claim "Toll" reads "Out of policy"

  Rule: The board browses claims by musician

    @board
    Scenario: What the board set is kept when the network comes back
      Given "Regular Member" has a pending claim "Parking"
      And I am logged in as a board member
      And I navigate to the expenses page
      When I open the musician "Regular Member"
      And I set the amount to reimburse for "Parking" to nothing
      And I write the note to the musician "Paid in cash"
      And the network drops and comes back
      Then the amount to reimburse for "Parking" reads "0%"
      And the note to the musician reads "Paid in cash"

    @board
    Scenario: A share set on a claim is the one its musician's page settles
      Given "Regular Member" has a pending claim "Parking"
      And I am logged in as a board member
      And I navigate to the expenses page
      When I open the musician "Regular Member"
      And I open the claim "Parking"
      And I type "30" as the share to reimburse
      And I go back
      Then the amount to reimburse for "Parking" reads "30%"
      When I settle the claims of the musician
      And I open the musician "Regular Member"
      Then the claim "Parking" reads "€3.75"

    @board
    Scenario: A share set but not settled is forgotten when the board leaves
      Given "Regular Member" has a pending claim "Parking"
      And I am logged in as a board member
      And I navigate to the expenses page
      When I open the musician "Regular Member"
      And I open the claim "Parking"
      And I type "30" as the share to reimburse
      And I click the "Events" link
      And I click the "Expenses" link
      And I open the musician "Regular Member"
      Then the amount to reimburse for "Parking" reads "100%"

  Rule: The board browses claims by event

    @board
    Scenario: Open an event to see its claims
      Given I am logged in as a board member
      And I navigate to the expenses page
      When I switch to the "By event" view
      And I open the first event
      Then I see the text "Gas"
      And I see the text "Toll"

    @board
    Scenario: An event says how far along its claims are
      Given an event has half its claims decided
      And I am logged in as a board member
      And I navigate to the expenses page
      When I switch to the "By event" view
      Then the "Half-Paid Gig" row reads "2/3 processed"

  Rule: A departure does not settle what the band owes

    A member who leaves stops being reachable — the roster drops them and their
    contact details go with the membership — but the claims they filed are still
    owed. They stay in the directory until every one of them is decided, and the
    board is told before a departure is made final.

    @board
    Scenario: A member who left stays listed while the band owes them
      Given a member left the band still owed a claim
      And I am logged in as a board member
      And I navigate to the expenses page
      Then I see the text "Quit Owedmember"
      And I see the text "Left"
      When I open the musician "Quit Owedmember"
      Then I see the text "Van rental"

    @board
    Scenario: Removing a musician says what is still owed to them
      Given "Regular Member" has a pending claim "Van rental"
      And I am logged in as a board member
      And I navigate to the musicians page
      When I open the musician detail for "Regular Member"
      And I start removing them
      Then I see the text "still pending"

  Rule: A claim can stand without an event

    Some purchases belong to no event: the fanfaron.app subscription, gear for the
    band. Such a claim carries the day of the purchase instead of an event's. The
    by-event directory gathers these claims under one "No event" row. Deleting an
    event keeps its claims: they stay in the history and the report as claims with
    no event, dated on the event's day (test_routers_events). They go back to the
    event if the board restores it (event-deletion-undo.feature).

    @member
    Scenario: Submit a claim with no event
      Given I am logged in as a member
      And I navigate to the new expense page
      When I choose no event for the claim
      And I fill in "Details" with "Music stands"
      And I fill in "Amount (€)" with "45.00"
      And I click the "Submit claim" button
      And I view the claim just submitted
      Then I see the text "Music stands"
      And I see the text "No event"

    @board
    Scenario: The by-event directory gathers claims with no event
      Given there is a pending claim "Subscription" with no event
      And I am logged in as a board member
      And I navigate to the expenses page
      When I switch to the "By event" view
      And I open the "No event" row
      Then I see the text "Subscription"
