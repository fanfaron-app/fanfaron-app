Feature: Board attendance management

  Board members answer for any musician on the event's musician list. Each
  musician's answer is a round button, as in the agenda: a tap moves it along
  present, maybe, absent. A menu beside it clears the answer, or sets the
  instrument the musician plays at this event only.

  An answer shows at once, before the server has it, and goes back with a
  message if the server refuses it. An instrument shows once the server has
  it: until then, the menu button of the musician waits.

  Background:
    Given I am logged in as a board member
    And there is an unanswered event "Attendance Test Event"

  Rule: Board members set and change individual musician attendance

    Scenario: Board sees all musicians with their answers
      Given I navigate to the events page
      When I open the event "Attendance Test Event"
      And I open the musician list
      Then I see the text "Existing User"
      And I see the text "Regular Member"
      And I can change "Regular Member"'s answer

    Scenario: A tap moves a musician's answer along
      Given I navigate to the events page
      When I open the event "Attendance Test Event"
      And I open the musician list
      Then "Regular Member"'s answer is "NOT_ANSWERED"
      When I tap "Regular Member"'s answer
      Then "Regular Member"'s answer is "PRESENT"
      When I tap "Regular Member"'s answer
      Then "Regular Member"'s answer is "MAYBE"
      When I tap "Regular Member"'s answer
      Then "Regular Member"'s answer is "ABSENT"
      When I tap "Regular Member"'s answer
      Then "Regular Member"'s answer is "PRESENT"

    Scenario: The answer set by the board shows on the event
      Given I navigate to the events page
      When I open the event "Attendance Test Event"
      And I open the musician list
      And I tap "Regular Member"'s answer
      And I go back
      Then the attendance summary counts 1 present

    Scenario: Board can reset musician to no response
      Given "Regular Member" has answered "PRESENT"
      And I navigate to the events page
      When I open the event "Attendance Test Event"
      And I open the musician list
      And I choose "Clear the answer" in "Regular Member"'s menu
      Then "Regular Member"'s answer is "NOT_ANSWERED"

    Scenario: An answer from the menu shows before the server has it
      Given "Regular Member" has answered "PRESENT"
      And the server holds back the board's answers
      And I navigate to the events page
      When I open the event "Attendance Test Event"
      And I open the musician list
      And I choose "Absent" in "Regular Member"'s menu
      Then "Regular Member"'s answer is "ABSENT"
      When the server answers
      Then "Regular Member"'s answer is "ABSENT"

    Scenario: An answer from the menu that the server refuses goes back
      Given "Regular Member" has answered "PRESENT"
      And the server refuses the board's answers
      And I navigate to the events page
      When I open the event "Attendance Test Event"
      And I open the musician list
      And I choose "Absent" in "Regular Member"'s menu
      Then "Regular Member"'s answer is "PRESENT"
      And I see the text "Could not update attendance"

    Scenario: An answer the server refuses is not sent again with the instrument
      Given "Regular Member" has answered "ABSENT"
      And the server refuses the board's answers that keep the usual instrument
      And I navigate to the events page
      When I open the event "Attendance Test Event"
      And I open the musician list
      And I choose "Present" in "Regular Member"'s menu
      And I set "Regular Member"'s instrument for this event to "Drums"
      Then "Regular Member"'s answer goes back to "ABSENT"
      When I reload the page
      Then "Regular Member"'s answer goes back to "ABSENT"

  Rule: Board members set the instrument a musician plays at one event

    A musician who plays another instrument for one event counts in that
    instrument's section, for this event only.

    Scenario: Board moves a musician to another section for one event
      Given "Regular Member" has answered "PRESENT"
      And I navigate to the events page
      When I open the event "Attendance Test Event"
      And I open the musician list
      And I choose the "Sections" view
      And I set "Regular Member"'s instrument for this event to "Drums"
      Then "Regular Member" is listed in the "Drums" section
      And "Regular Member" is shown playing "Drums" at this event only

    Scenario: The menu waits while a new instrument is on its way
      Given "Regular Member" has answered "PRESENT"
      And the server holds back the board's answers
      And I navigate to the events page
      When I open the event "Attendance Test Event"
      And I open the musician list
      And I choose the "Sections" view
      And I set "Regular Member"'s instrument for this event to "Drums"
      Then the "Options for Regular Member" button waits for the server
      When the server answers
      Then "Regular Member" is shown playing "Drums" at this event only
      And the "Options for Regular Member" button no longer waits for the server

    Scenario: The instrument waits for an answer
      Given I navigate to the events page
      When I open the event "Attendance Test Event"
      And I open the musician list
      Then "Regular Member"'s menu offers no instrument for this event
