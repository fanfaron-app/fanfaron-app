Feature: Attendance

  A big band cannot see at a glance, from a list of forty names, which section
  is short for an event. So the top of an event shows the board how many
  musicians each section has present, plus how many might come. It sits in the
  event's "Who is coming" summary. One section is one tap away: the summary
  opens the musician list on that section, where the board sets answers and
  sees who has not replied.

  When the band counts heads (playability on and a minimum set for the
  section), the summary names what is missing: each section short of its
  minimum shows its count in yellow or red. The musician list has the
  minimums. The complete sections show without a colour when all the sections
  fit on one row. When they do not, the complete ones are only counted,
  together. Otherwise the summary shows every section, with the numbers alone.

  Such a band also has optional sections, with no minimum to meet. One where
  somebody is present counts as complete. One that nobody fills is left out of
  the summary, to save room; its musicians are still in the list. A band that
  sets no minimum keeps every section, since an empty one is then exactly what
  the board looks for.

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

    @board
    Scenario: The musician list counts a section with no minimum
      Given I am logged in as a board member
      And there is an unanswered event "Attendance Test Event"
      And "Regular Member" has answered "PRESENT"
      And I navigate to the events page
      And I open the event "Attendance Test Event"
      When I pick "Regular Member"'s section in the summary
      Then "Regular Member"'s section of the musician list shows 1 present

    # A tile shows the instrument and the count, not the section's name: with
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

  Rule: The summary shows what is missing when the band counts heads

    @board
    Scenario: A section short of its minimum shows it
      Given I am logged in as a board member
      And an event exists with instrument minimums configured
      And one section has fewer present plus maybe than required
      When I navigate to the event detail
      Then that section is marked as short in the summary

    @board
    Scenario: The complete sections show when there is room
      Given I am logged in as a board member
      And an event exists with instrument minimums configured
      And enough musicians have responded "Present" to meet all minimums
      When I navigate to the event detail
      Then the section summary has a "Trumpet" section
      And the section summary has a "Tuba" section

    @board
    Scenario: In a narrow window, one sentence says that all sections are complete
      Given the window is as narrow as a small phone
      And I am logged in as a board member
      And an event exists with instrument minimums configured
      And enough musicians have responded "Present" to meet all minimums
      When I navigate to the event detail
      Then the event says that all sections are complete

    @board
    Scenario: In a narrow window, the complete sections are counted together
      Given the window is as narrow as a small phone
      And I am logged in as a board member
      And an event exists with instrument minimums configured
      And musicians have responded
      When I navigate to the event detail
      Then the section summary has a "Trumpet" section
      And the section summary has no "Tuba" section
      When I pick the complete sections in the summary
      Then I see the heading "Musicians"

    @board
    Scenario: An optional section nobody fills is left out
      Given I am logged in as a board member
      And an event exists with instrument minimums configured
      And the band has a banjo player with no minimum to meet
      When I navigate to the event detail
      Then the section summary has no "Banjo" section
      And the section summary has a "Tuba" section
