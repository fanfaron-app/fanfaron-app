@contact-visibility
Feature: Member contact visibility

  Members choose, in each band, whether the other members see their email and
  phone. Board members and the member themselves always see the full details.

  Rule: Email is shared by default, phone is opt-in

    @member
    Scenario: Default settings expose the email but not the phone
      Given "Existing User" keeps the default contact sharing settings
      And I am logged in as a member
      And I navigate to the musicians page
      When I open the musician detail for "Existing User"
      Then I see their email
      But I do not see their phone

    @member
    Scenario: A member who opts in to sharing their phone is visible
      Given "Existing User" shares their email and shares their phone
      And I am logged in as a member
      And I navigate to the musicians page
      When I open the musician detail for "Existing User"
      Then I see their phone

  Rule: A member can hide each contact field from other members

    @member
    Scenario: Hiding only the email
      Given "Existing User" hides their email and shares their phone
      And I am logged in as a member
      And I navigate to the musicians page
      When I open the musician detail for "Existing User"
      Then I do not see their email
      But I see their phone

    @board
    Scenario: Board members are exempt
      Given "Regular Member" hides their email and hides their phone
      And I am logged in as a board member
      And I navigate to the musicians page
      When I open the musician detail for "Regular Member"
      Then I see their email
      And I see their phone

    @member
    Scenario: A member always sees their own details
      Given "Regular Member" hides their email and hides their phone
      And I am logged in as a member
      And I navigate to the musicians page
      When I open the musician detail for "Regular Member"
      Then I see their email
      And I see their phone

  Rule: Sharing ends with the membership

    Sharing was consent to being reachable while in the band, so it stops when
    the membership does — for the board too, the viewer that otherwise sees
    every field regardless of the flags.

    @board
    Scenario: An organizer who left keeps their name but not the way to reach them
      Given "Regular Member" shares their email and shares their phone
      And there is an event "Gig Without Its Organizer" that a plain member organizes
      And "Regular Member" has left the band
      And I am logged in as a board member
      And I navigate to the events page
      When I open the event "Gig Without Its Organizer"
      Then "Regular Member" is shown without a contact link

  Rule: A member's card offers the ways to reach them that they share

    Tapping a member's avatar or name on an event opens their card, with a
    button for each way to reach them.

    @member
    Scenario: Calling, texting or emailing an organizer from their card
      Given "Existing User" shares their email and shares their phone
      And there is an event "Gig With A Reachable Organizer" that "Existing User" organizes
      And I am logged in as a member
      And I navigate to the events page
      When I open the event "Gig With A Reachable Organizer"
      And I open the card of "Existing User"
      Then the card offers to call, text and email them

    @member
    Scenario: Reaching the author of an announcement from their card
      Given "Existing User" shares their email and shares their phone
      And "Existing User" published the announcement "Rehearsal Moved To Thursday"
      And I am logged in as a member
      And I navigate to the announcements page
      When I open the announcement "Rehearsal Moved To Thursday"
      And I open the card of "Existing User"
      Then the card offers to call, text and email them

    @board
    Scenario: Reaching the member behind an expense claim from their card
      The expense does not carry the claimant's contact details: the card
      reads them off the member list.

      Given "Regular Member" shares their email and shares their phone
      And "Regular Member" filed the expense claim "Train To The Festival"
      And I am logged in as a board member
      When I open the expense claim "Train To The Festival"
      And I open the card of "Regular Member"
      Then the card offers to call, text and email them

    @member
    Scenario: Reaching a member from the attendance table
      Given "Existing User" shares their email and shares their phone
      And there is an event "Gig In The Attendance Table" tomorrow
      And I am logged in as a member
      And I navigate to the events page
      When I select the "Table view" option
      And I open the card of "Existing User"
      Then the card offers to call, text and email them

  Rule: Visibility is set per band

    @member
    Scenario: Hidden in one band, shared in another
      Given "Existing User" hides their email and hides their phone
      And "Existing User" shares their phone in band B
      And I am a member of band B
      And I am logged in as a member
      When I open the contact details of "Existing User" in band A
      Then I do not see their phone
      When I open the contact details of "Existing User" in band B
      Then I see their phone
