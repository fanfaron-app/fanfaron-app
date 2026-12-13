Feature: Attendance

  A big band cannot see at a glance, from a list of forty names, which section
  is short for an event. So the top of an event shows the board how many
  musicians each section has present, plus how many might come. It sits in the
  event's "Who is coming" summary. One section is one tap away: the summary
  opens the musician list on that section, where the board sets answers and
  sees who has not replied.

  When the band counts heads (playability on and a minimum set for the
  section), each section takes the colour its indicator already has: green,
  yellow or red. Otherwise the summary shows the numbers alone.

  Such a band also has optional sections, with no minimum to meet. One that
  nobody fills is left out of the summary, to save room; its musicians are
  still in the list. A band that sets no minimum keeps every section, since an
  empty one is then exactly what the board looks for.

  Rule: The board sees how many are present in each section

    @board
    Scenario: Each section shows its present and maybe counts
      Given I am logged in as a board member
      And there is an unanswered event "Attendance Test Event"
      And "Regular Member" has answered "PRESENT"
      And "Existing User" has answered "MAYBE"
      And I navigate to the events page
      When I open the event "Attendance Test Event"
      Then the section summary shows "Regular Member"'s section with 1 present
      And the section summary shows "Existing User"'s section with 1 maybe

    @board
    Scenario: A section opens the musician list on its musicians
      Given I am logged in as a board member
      And there is an unanswered event "Attendance Test Event"
      And I navigate to the events page
      And I open the event "Attendance Test Event"
      When I pick "Regular Member"'s section in the summary
      Then I see the heading "Musicians"
      And "Regular Member"'s section of the musician list is in view

    # A chip shows the instrument and the count, not the section's name: with
    # a mouse, the name shows in a tooltip. A touch screen has no hover.
    @board
    Scenario: With a mouse, a section shows its name
      Given I am logged in as a board member
      And there is an unanswered event "Attendance Test Event"
      And I navigate to the events page
      And I open the event "Attendance Test Event"
      When I point at "Regular Member"'s section in the summary
      Then a tooltip names "Regular Member"'s section

    @member
    Scenario: A member does not see the summary
      Given I am logged in as a member
      And there is an unanswered event "Attendance Test Event"
      And I navigate to the events page
      When I open the event "Attendance Test Event"
      Then I do not see the section summary

  Rule: Sections take their playability colour when the band counts heads

    @board
    Scenario: A section short of its minimum shows it
      Given I am logged in as a board member
      And an event exists with instrument minimums configured
      And one section has fewer present plus maybe than required
      When I navigate to the event detail
      Then that section is marked as short in the summary

    @board @optional-section
    Scenario: An optional section nobody fills is left out
      Given I am logged in as a board member
      And an event exists with instrument minimums configured
      And the band has a banjo player with no minimum to meet
      When I navigate to the event detail
      Then the section summary has no "Banjo" section
      And the section summary has a "Tuba" section
