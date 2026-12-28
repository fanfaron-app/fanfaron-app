Feature: Musicians

  Board members can invite musicians and set each one's role.
  Regular members can view the member list but not manage it.

  Rule: Board members manage the musician roster

    An invitation waits until the person answers. A former member invited
    again stays a former member until they accept: their past in the band
    stays theirs. The board can withdraw an invitation. The band keeps a trace
    of every invitation and its answer, but not the address it went to once
    it is declined or withdrawn.

    @board
    Scenario: Navigate to members page
      Given I am logged in as a board member
      And I navigate to the musicians page
      Then I see the text "Regular Member"

    @board
    Scenario: See member list with instruments
      Given I am logged in as a board member
      And I navigate to the musicians page
      Then I see the heading "Musicians"
      And I see the text "Existing User"
      And I see the text "Regular Member"
      And musicians have instruments assigned

    @board
    Scenario: See invite link
      Given I am logged in as a board member
      And I navigate to the musicians page
      Then I see the "Invite a musician" link

    @board
    Scenario: Invite a musician
      Given I am logged in as a board member
      And I navigate to the musicians page
      When I click the "Invite a musician" link
      And I invite a musician with a unique email
      Then I see the text "Pending invitations"

    @board
    Scenario: Invite a musician to the board
      Given I am logged in as a board member
      And I navigate to the musicians page
      When I click the "Invite a musician" link
      And I invite a musician to the board with a unique email
      Then the pending invitation offers a board seat

    @board
    Scenario: Offer a board seat in a pending invitation
      Given I am logged in as a board member
      And the band has a pending invitation
      And I navigate to the musicians page
      When I offer a board seat in the invitation to "pending-invite@example.com"
      Then the invitation to "pending-invite@example.com" offers a board seat

    @board
    Scenario: Invite again someone who did not answer in time
      Given I am logged in as a board member
      And the band has an invitation nobody answered in time
      And I navigate to the musicians page
      Then I see the text "Expired invitations"
      When I click the "Invite again" button
      Then I see the text "Pending invitations"
      And I do not see the text "Expired invitations"

    @board
    Scenario: Cancel pending invitation
      Given I am logged in as a board member
      And the band has a pending invitation
      And I navigate to the musicians page
      Then I see the text "Pending invitations"
      When I cancel the pending invitation
      Then I do not see the text "Pending invitations"

  Rule: Every musician is a member, a board member or a guest

    The three roles are exclusive, so one control sets them. Members and board
    members are on the line-up; a guest is a former or occasional player who
    reads everything a member reads but is off the line-up: the band does not
    notify them of its activity and events do not list them until they have
    answered. The board sets member or guest, and invites a musician onto the
    board: they join it once they accept. A musician sets their own role only
    between member and guest, from the membership page or their own card,
    because the board seat is handed out, never taken. A board member who
    gives up their own seat confirms first: only another board member can give
    it back. The last board member leaves the board once someone else joins
    it.

    @board @guest
    Scenario: Board moves a member off the line-up
      Given I am logged in as a board member
      And I navigate to the musicians page
      When I set "Regular Member" role to "GUEST"
      Then "Regular Member" is listed as a guest

    @board @guest
    Scenario: Board brings a guest back onto the line-up
      Given I am logged in as a board member
      And I navigate to the musicians page
      When I set "Regular Member" role to "GUEST"
      And I set "Regular Member" role to "MEMBER"
      Then "Regular Member" is not listed as a guest

    @board
    Scenario: Inviting a member onto the board, then withdrawing it
      Given I am logged in as a board member
      And I navigate to the musicians page
      When I invite "Regular Member" onto the board
      Then the "Regular Member" role is "MEMBER"
      And I see the text "Invitation sent to Regular Member"
      And I see the text "Awaiting response, until"
      When I withdraw the board invitation
      Then I do not see the "Withdraw" button

    @member
    Scenario: A member joins the board from the feed
      Given the board has invited me onto it
      And I am logged in as a member
      When I open the board invitation from the feed
      And I click the "Join the board" button
      Then I am on the board

    @member
    Scenario: A member turns the board down
      Given the board has invited me onto it
      And I am logged in as a member
      When I open the board invitation from the feed
      And I click the "Decline" button
      Then I am still a member

    @board
    Scenario: A band always keeps a board member
      Given I am logged in as a board member
      And I navigate to the musicians page
      When I open the musician detail for "Existing User"
      Then the "MEMBER" role option is disabled
      And the "GUEST" role option is disabled
      And I see the text "at least one board member"

    @member @guest
    Scenario: A member steps off the line-up on their own
      Given I am logged in as a member
      And I open the membership settings page
      When I click the "Become a guest" button
      Then I see the "Become a member again" button
      When I click the "Become a member again" button
      Then I see the "Become a guest" button

    @member @guest
    Scenario: A member steps off the line-up from their own card
      Given I am logged in as a member
      And I navigate to the musicians page
      When I open the musician detail for "Regular Member"
      And I click the "Guest" button
      Then the "Regular Member" role is "GUEST"

    @board
    Scenario: Stepping down from the board on my own card asks first
      Given "Regular Member" is on the board
      And I am logged in as a board member
      And I navigate to the musicians page
      When I open the musician detail for "Existing User"
      And I click the "Member" button
      Then I see the text "Are you sure you want to leave the board?"
      When I confirm the dialog
      Then the "Existing User" role is "MEMBER"

    @board @guest
    Scenario: Becoming a guest from the board asks first
      Given "Regular Member" is on the board
      And I am logged in as a board member
      And I open the membership settings page
      When I click the "Become a guest" button
      Then I see the text "Are you sure you want to leave the board?"
      When I confirm the dialog
      Then I see the "Become a member again" button

    @board
    Scenario: The sole board member is told how to hand over
      Given I am logged in as a board member
      And I open the membership settings page
      Then I see the text "Nobody else is on the board."
      And the "Become a guest" button is disabled
      And the "Leave board" button is disabled
      When I click the "Choose a musician" link
      Then I see the heading "Musicians"

  Rule: Guests keep full access but stay off events

    @member @guest
    Scenario: A guest reads the band like any member
      Given "Regular Member" is a guest of the band
      And I am logged in as a member
      And I navigate to the events page
      Then I see the heading "Events"

    @board @guest
    Scenario: A guest is absent from an event until the board brings them in
      Given there is an event "Guest Test Gig"
      And "Regular Member" is a guest of the band
      And I am logged in as a board member
      And I navigate to the events page
      When I open the event "Guest Test Gig"
      And I open the musician list
      Then I see the text "Existing User"
      And I do not see the text "Regular Member"
      When I add the guest "Regular Member" to the event
      Then I see the text "Regular Member"

  Rule: "All my bands" gathers the bands I am on the line-up of

    A guest keeps full access to their band, but reads it one band at a time.
    The aggregated scope therefore covers the bands the musician plays in, so
    the ones they only guest for never drown the ones they answer for. Below
    two of those, there is nothing left to aggregate and the entry goes away —
    the bands stay reachable from the switcher, one by one.

    @board @guest
    Scenario: Events from the bands I play in show up in All my bands
      Given band "B" has an event "Band B Gig"
      And I am logged in as a board member
      And I navigate to the all-bands events page
      Then I see the text "Band B Gig"

    @board @guest
    Scenario: Events from a band I only guest for stay out of All my bands
      Given band "B" has an event "Band B Gig"
      And there is an event "Bastille Day" in band A
      And "Existing User" is a guest of band "B"
      And I am logged in as a board member
      And I navigate to the all-bands events page
      Then I see the text "Bastille Day"
      And I do not see the text "Band B Gig"

    @board @guest
    Scenario: All my bands disappears when I play in a single band
      Given I am logged in as a board member
      And I navigate to the events page
      Then I see the "All my bands" entry
      When "Existing User" is a guest of band "B"
      And I navigate to the events page
      Then I do not see the "All my bands" entry

  Rule: The arrows and the swipe follow the members list

    From a musician's card, the next and previous ones are those of the list
    beside it, in its order. The board goes on from the pending invitations to
    the members, then to the members who left. The arrow keys move like the
    swipe.

    @board
    Scenario: Go from one musician's card to the next
      Given I am logged in as a board member
      And I navigate to the musicians page
      When I open the musician detail for "Existing User"
      And I go to the next one
      Then I see the heading "Regular Member"
      When I go to the previous one
      Then I see the heading "Existing User"

    @board
    Scenario: Swipe from a pending invitation to the first member on a phone
      Given the window is compact
      And the band has a pending invitation
      And I am logged in as a board member
      And I navigate to the musicians page
      When I open the musician detail for "pending-invite@example.com"
      And I swipe to the next musician
      Then I see the heading "Existing User"
      And the top bar reads "Existing User"

  Rule: Regular members have limited access

    Members can view the musician list but cannot invite anyone or change roles.

    @member
    Scenario: Member sees members but not management controls
      Given I am logged in as a member
      And I navigate to the musicians page
      Then I see the heading "Musicians"
      And I see the text "Existing User"
      And I see the text "Regular Member"
      And I do not see the "Invite a musician" link
      When I open the musician detail for "Existing User"
      Then I do not see the role selector

  Rule: Board members share an invitation link

    @board
    Scenario: Generate a shareable invitation link
      Given I am logged in as a board member
      And I navigate to the musicians page
      When I click the "Invite a musician" link
      Then I see a shareable invitation link
      And I see the text "expires"
