Feature: Second demo band

  The demo band counts as one of the user's bands (see demo-band.feature). A
  user of one band thus sees the views of several bands as soon as the demo is
  open. A founder with no band of their own only has the demo, so they add a
  second demo band to see the same.

  Rule: The user can add a second demo band

    A founder with no band of their own sees, with two demo bands, what a
    musician of several bands sees. The profile's demo pane turns the second
    band on or off. The user plays in it as a member, not on its board, with a
    few musicians of the first demo. Its events clash with the first demo's:
    one overlap left unanswered, one on the same day, and one the user already
    settled. It has no sheet music and no expenses.

    The second band is part of the demo. It shows the demo banner and follows
    the demo: leaving the demo, or its expiry, deletes both bands, and starting
    over brings both back as new. Turning the second band off deletes it alone.

    Scenario: A founder sees the clashes between two demo bands
      Given I am logged in as "demo-pair@example.com", who has no band
      And I opened a demo band
      When I navigate to the profile page
      And I click the "Demo band" link
      And I turn the second demo band on
      And I navigate to the all-bands events page
      Then I see a clash between the two demo bands

    Scenario: Both demo bands are marked in the band menu
      Given I am logged in as a board member
      And I opened a demo band with a second band
      When I open the band menu
      Then both demo bands are marked "Demo"

    Scenario: Turning the second band off keeps the demo
      Given I am logged in as a board member
      And I opened a demo band with a second band
      When I navigate to the profile page
      And I click the "Demo band" link
      And I turn the second demo band off
      And I confirm the dialog
      Then I have a demo band without a second band

    Scenario: Starting over brings the second band back
      Given I am logged in as a board member
      And I opened a demo band with a second band
      When I click the "Start over" button
      And I confirm the dialog
      Then I have a demo band with a second band

  Rule: Leaving the demo deletes its second band too

    Scenario: Leaving the demo deletes both demo bands
      Given I am logged in as a board member
      And I opened a demo band with a second band
      When I click the "Leave the demo" button
      And I confirm the dialog
      Then I have no demo band
      And no demo band is in the band menu
