Feature: Account closure

  Users can permanently close their own account from the "Your data" page of
  the settings. Closing is immediate and irreversible: personal data is erased,
  band memberships are severed, and content they authored is kept under an
  anonymous "Deleted user".
  A user who is the only board member of a band must resolve that first.

  Rule: The sole board member of a band is blocked

    Scenario: The only board member cannot close their account
      Given I am logged in as a board member
      And I navigate to my data page
      Then I see the text "You are the only board member of"
      And I do not see the "Close account" button

  Rule: A user with no blocking band can close their account

    Scenario: Closing the account logs out and returns to the landing page
      Given I am logged in as a new user
      And I navigate to my data page
      When I close my account
      Then I am on the "home" page

  Rule: A closed account is no longer named by what it left behind

    Once the account is closed, the activity feed calls its author "Deleted
    user" at once, in the entries written before the closure too.

    Scenario: The activity feed stops naming a member who closed their account
      Given a member who published an announcement has closed their account
      And I am logged in as a member
      When I navigate to the activity page
      Then I see the text "Deleted user"
      And I do not see the text "Gwen Formermember"
