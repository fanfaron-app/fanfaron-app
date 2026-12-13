Feature: Demo band

  A new band is empty, so its founder cannot see what the app does. A demo band
  shows the app full of content: musicians, events with answers, sheet music,
  setlists, announcements and expenses. The user sits on its board and can try
  everything. When they are ready, they create their own band from scratch. The
  demo is never turned into a real band.

  Rule: Any account can open a demo band

    The demo does not depend on who may create a band. It is offered where a
    founder looks for a way to start: the screen that asks how to start, which
    is the home of an account with no band yet. The profile has a pane for it
    too, below the band creation, which explains it and turns it on or off.

    Scenario: A new user chooses between creating a band and the demo
      Given I am on the login page
      When I fill in "Email address" with "demo-new@example.com"
      And I click the "Get code" button
      And I enter the OTP code for "demo-new@example.com"
      And I click the "Verify" button
      And I fill in "Your name" with "Camille Brass"
      And I click the "Continue" button
      Then I am on the "start" page
      And I see the "Create my band" link
      And I see the "Explore a demo band" button
      When I click the "Explore a demo band" button
      Then I am on the demo band's activity page

    Scenario: A user with no band who leaves the demo can open it again
      Given I am logged in as "demo-home@example.com", who has no band
      And I opened a demo band
      When I click the "Leave the demo" button
      And I confirm the dialog
      Then I am on the "start" page
      And I see the "Explore a demo band" button

    Scenario: A member of a band turns the demo on from the profile
      Given I am logged in as a board member
      When I navigate to the profile page
      And I click the "Demo band" link
      And I turn the demo band on
      And I click the "Go to the demo" link
      Then I am on the demo band's activity page

  Rule: The demo is full of content, dated around today, in the user's language

    The content is built from translated templates when the demo is opened.
    Events fall before and after today, so the demo has a past and a future,
    with answers from its made-up musicians. Every feature is turned on. The
    sheet music is in the public domain.

  Rule: The user is on the demo's board and can change everything

    Uploads work as in any band. The files go with the demo.

  Rule: The demo is always marked as a demo

    Scenario: Every page of the demo shows the demo banner
      Given I am logged in as a board member
      And I opened a demo band
      When I navigate to the demo's expenses page
      Then I see the demo banner
      And I see the "Create my band" link
      And I see the "Leave the demo" button

    Scenario: The band switcher marks the demo
      Given I am logged in as a board member
      And I opened a demo band
      When I open the band menu
      Then the demo band is marked "Demo"

  Rule: Nothing about the demo reaches anyone

    Its musicians are made up, with addresses and phone numbers that reach
    nobody. Nobody real can be invited into it, and it sends no e-mail, SMS or
    push notification.

    Scenario: The demo cannot invite anyone
      Given I am logged in as a board member
      And I opened a demo band
      When I navigate to the demo's musicians/invite page
      Then I see the text "Create your own band to invite your musicians"
      And I do not see the "Share the link" button

  Rule: The demo stays apart from the user's real bands

    Its made-up events and expenses never mix with real ones: the views of all
    bands, their badges and the personal calendar feed leave it out. It is
    billed nothing, and it does not keep the user from creating a band.

    Scenario: The all-bands views leave the demo out
      Given I am logged in as a board member
      And I opened a demo band
      And band "A" has an event "Real street party"
      And I created an event "Demo street party" in the demo
      When I navigate to the all-bands events page
      Then I see the text "Real street party"
      And I do not see the text "Demo street party"

    Scenario: A user whose only band is the demo gets back to it
      Given I am logged in as "demo-only@example.com", who has no band
      And I opened a demo band
      When I navigate to the all-bands activity page
      Then I am on the "start" page
      And I see the "Continue the demo" link

    Scenario: The demo does not block band creation
      Given I am logged in as "demo-founder@example.com", who has no band
      And I opened a demo band
      When I open the band creation page
      And I fill in "Band name" with "Founders Brass Band"
      And I choose "Trumpet" as my instrument
      And I click the "Create band" button
      Then I am on the "member invitation" page

  Rule: Each account has one demo, which it can start over

    Starting over is limited to a few times a day.

    Scenario: Opening the demo again goes back to the same one
      Given I am logged in as a board member
      And I opened a demo band
      And I created an event "Test gig" in the demo
      When I navigate to the profile page
      And I click the "Demo band" link
      And I click the "Go to the demo" link
      Then I see the event "Test gig" in the demo's events

    Scenario: Starting over brings the demo back as new
      Given I am logged in as a board member
      And I opened a demo band
      And I created an event "Test gig" in the demo
      When I click the "Start over" button
      And I confirm the dialog
      Then I do not see the event "Test gig" in the demo's events

  Rule: The demo ends when the user leaves it, or 30 days after their last visit

    Leaving deletes the demo at once, with its files. A demo nobody opened for
    30 days is deleted the same way, at night.

    Scenario: Leaving the demo deletes it
      Given I am logged in as a board member
      And I opened a demo band
      When I click the "Leave the demo" button
      And I confirm the dialog
      Then I have no demo band
      And the demo band is not in the band menu

    Scenario: Turning the demo off from the profile deletes it
      Given I am logged in as a board member
      And I opened a demo band
      When I navigate to the profile page
      And I click the "Demo band" link
      And I turn the demo band off
      And I confirm the dialog
      Then I have no demo band

  Rule: The user creates their own band from the demo

    The real band starts empty. Nothing is copied from the demo, which stays
    until the user leaves it or it expires.

    Scenario: Create my band from the demo banner
      Given I am logged in as a board member
      And I opened a demo band
      When I click the "Create my band" link
      Then I am on the "new band" page
