Feature: Events in the activity feed

  The feed shows what is about to happen at its top, and keeps what happened
  in its timeline. Imminent events are the ongoing ones and the ones that
  start today or tomorrow. Past events are the confirmed events that are over.
  The feed shows the same thing for one band and for all my bands.

  Background:
    Given I am logged in as a member

  Rule: Imminent events sit at the top of the feed

    Scenario: An event that starts tomorrow is imminent
      Given an event of my band starts tomorrow
      When I navigate to the activity page
      Then the event is at the top of the feed

    Scenario: An ongoing event is imminent
      Given an event of my band started an hour ago and ends in two hours
      When I navigate to the activity page
      Then the event is at the top of the feed
      And it says the event is ongoing

    Scenario: An event in three days is not imminent
      Given an event of my band starts in three days
      When I navigate to the activity page
      Then the event is not at the top of the feed

    Scenario: A cancelled event is not imminent
      Given a cancelled event of my band starts tomorrow
      When I navigate to the activity page
      Then the event is not at the top of the feed

    Scenario: An event I declined is not imminent for me
      Given an event of my band starts tomorrow
      And I answered that I am absent
      When I navigate to the activity page
      Then the event is not at the top of the feed

    Scenario: Imminent events show across all my bands too
      Given an event of my band starts tomorrow
      When I navigate to the activity page of all my bands
      Then the event is at the top of the feed

  Rule: An imminent event offers the one action that helps now

    Scenario: I have not answered an imminent event
      Given an event of my band starts tomorrow
      And I have not answered it
      When I navigate to the activity page
      Then the event row has one attendance button
      When I tap the attendance button
      Then I am marked present

    Scenario: I answered an imminent event that has a location
      Given an event of my band starts tomorrow at "Le Yack, Bègles"
      And I answered that I am present
      When I navigate to the activity page
      Then the event row has a directions button to "Le Yack, Bègles"
      And it shows that I am present

    Scenario: An imminent event without a location has no directions button
      Given an event of my band starts tomorrow without a location
      And I answered that I am present
      When I navigate to the activity page
      Then the event row has no directions button

  Rule: Past events stay in the timeline

    Scenario: A confirmed event that is over joins the feed
      Given a confirmed event of my band ended an hour ago
      When the feed records the events that are over
      And I navigate to the activity page
      Then the feed says the event took place

    Scenario: An event that was not confirmed does not join the feed
      Given an event of my band that was never confirmed ended an hour ago
      When the feed records the events that are over
      And I navigate to the activity page
      Then the feed does not say the event took place

    Scenario: An event joins the feed only once
      Given a confirmed event of my band ended an hour ago
      When the feed records the events that are over
      And the feed records the events that are over again
      And I navigate to the activity page
      Then the feed says once that the event took place

    Scenario: A past event shows my attendance
      Given a confirmed event of my band ended an hour ago
      And I answered that I was present
      And the feed has recorded that the event took place
      When I navigate to the activity page
      Then the past event shows that I was present

  Rule: A past event offers its expenses to those who were there

    Only those who were present get the shortcut, the board included: the
    board reaches any event's claims from the expenses section. Until the
    event has claims I can see, the button files one. Then it says how many
    and opens them: every claim on the event for the board, my own for anybody
    else. A new claim is filed from there.

    Scenario: A musician who was present can claim expenses
      Given my band uses expenses
      And a confirmed event of my band ended an hour ago
      And I answered that I was present
      And the feed has recorded that the event took place
      When I navigate to the activity page
      Then the past event has an expense button
      When I tap the expense button
      Then I am on the new expense page, with the event already picked

    Scenario: A musician who was absent cannot claim expenses from the feed
      Given my band uses expenses
      And a confirmed event of my band ended an hour ago
      And I answered that I was absent
      And the feed has recorded that the event took place
      When I navigate to the activity page
      Then the past event has no expense button

    Scenario: The board who was absent gets no shortcut either
      Given I am a board member of my band
      And my band uses expenses
      And a confirmed event of my band ended an hour ago
      And I answered that I was absent
      And the feed has recorded that the event took place
      When I navigate to the activity page
      Then the past event has no expense button

    Scenario: Once I filed a claim, the button says how many and opens them
      Given my band uses expenses
      And a confirmed event of my band ended an hour ago
      And I answered that I was present
      And I filed a claim "Train ticket" on it
      And the feed has recorded that the event took place
      When I navigate to the activity page
      Then the expense button reads "1"
      When I tap the expense button
      Then I see my claim "Train ticket" among the event's claims

    Scenario: No expense button when the band does not use expenses
      Given my band does not use expenses
      And a confirmed event of my band ended an hour ago
      And I answered that I was present
      And the feed has recorded that the event took place
      When I navigate to the activity page
      Then the past event has no expense button
