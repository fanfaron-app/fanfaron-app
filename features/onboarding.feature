Feature: Onboarding

  A new user first tells us who they are, then either creates a band or joins
  one they were invited to. When creating, they can adjust the band's instruments;
  right after, they are prompted to bring their bandmates in. Whether creating or
  joining, they pick the instrument they play: everyone plays.

  Rule: A new user sets their identity before anything else

    Scenario: New user is sent to the identity screen after verifying
      Given I am on the login page
      When I fill in "Email address" with "onboard-verify@example.com"
      And I click the "Get code" button
      Then I am on the "verification" page
      When I enter the OTP code for "onboard-verify@example.com"
      And I click the "Verify" button
      Then I am on the "welcome" page
      And I see the heading "Welcome!"

    Scenario: Continue is disabled until a name is provided
      Given I am on the login page
      When I fill in "Email address" with "onboard-name@example.com"
      And I click the "Get code" button
      And I enter the OTP code for "onboard-name@example.com"
      And I click the "Verify" button
      Then I am on the "welcome" page
      And the "Continue" button is disabled
      When I fill in "Your name" with "Camille Brass"
      Then the "Continue" button is enabled

    Scenario: After setting a name, a user with no band creates one
      Given I am on the login page
      When I fill in "Email address" with "onboard-create@example.com"
      And I click the "Get code" button
      And I enter the OTP code for "onboard-create@example.com"
      And I click the "Verify" button
      And I fill in "Your name" with "Camille Brass"
      And I click the "Continue" button
      Then I am on the "start" page
      When I click the "Create my band" link
      Then I am on the "band creation" page

    Scenario: A user who already set their identity skips the screen
      Given I am logged in as a board member
      When I open the identity screen
      Then I am on the "activity" page

  Rule: Until they belong to a band, a user sees their account and can sign out

    Someone who signed in with the wrong account must be able to leave. Without
    a band there is no navigation to reach the profile, so every screen shows
    the account and a way out instead.

    Scenario: Signing out from the identity screen
      Given I am on the login page
      When I fill in "Email address" with "onboard-logout@example.com"
      And I click the "Get code" button
      And I enter the OTP code for "onboard-logout@example.com"
      And I click the "Verify" button
      Then I see the text "Signed in as onboard-logout@example.com"
      When I click the "Logout" button
      Then I am on the "home" page

    Scenario: Signing out from a section page before joining a band
      Given I am logged in as "onboard-noband@example.com", who has no band
      When I navigate to the all-bands events page
      Then I see the text "Signed in as onboard-noband@example.com"
      When I click the "Logout" button
      Then I am on the "home" page

    Scenario: The home page tells which account a board member should invite
      An account with no band and no invitation has no feed: its home is the
      screen that asks how to start.

      Given I am logged in as "onboard-empty@example.com", who has no band
      When I navigate to the all-bands activity page
      Then I am on the "start" page
      And I see the text "Ask a board member to invite you with this account"
      And I see the text "onboard-empty@example.com"
      And I see the "Create my band" link

    Scenario: Signing out from an invitation link leads back to it
      Signing out there is how one swaps a wrong account for the right one, so
      the invitation stays on screen, ready for the next sign-in.

      Given a board member has created an invitation link for their band
      When I open the invitation link as a new user
      And I fill in "Email address" with "linkleaver@example.com"
      And I click the "Get code" button
      And I enter the OTP code for "linkleaver@example.com"
      And I click the "Verify" button
      And I fill in "Your name" with "Alex Reed"
      And I click the "Continue" button
      Then I am on the "invitation link" page
      And I see the text "Signed in as linkleaver@example.com"
      When I click the "Logout" button
      Then I am on the "invitation link" page
      And I see the text "Sign in to accept"

  Rule: A dedicated screen creates a band

    Scenario: The create button is disabled without a name
      Given I am logged in as a board member
      When I open the band creation page
      Then the "Create band" button is disabled

    Scenario: Reach the create-band pane from the profile page
      Given I am logged in as a board member
      When I navigate to the profile page
      And I click the "Create a band" link
      Then I am on the "new band" page
      And I see the heading "Create a band"

    Scenario: Create a band with a section disabled
      Given I am logged in as a board member
      When I open the band creation page
      And I fill in "Band name" with "Quiet Brass Band"
      And I choose "Trumpet" as my instrument
      And I expand the "Features" section
      And I toggle the "Expenses" section
      And I click the "Create band" button
      Then I am on the "member invitation" page
      When I open the activity page for the current band
      Then I see the "Events" link
      And I do not see the "Expenses" link

  Rule: When creating a band, the founder can adjust its instruments

    Scenario: A new band starts with default instruments selected
      Given I am logged in as a board member
      When I open the band creation page
      And I expand the "Instruments" section
      Then the "Trumpet" instrument is selected
      And the "Trombone" instrument is selected

    Scenario: Remove an instrument before creating the band
      Given I am logged in as a board member
      When I open the band creation page
      And I fill in "Band name" with "Lean Brass Crew"
      And I expand the "Instruments" section
      And I unselect the "Sousaphone" instrument
      And I choose "Trumpet" as my instrument
      And I click the "Create band" button
      Then I am on the "member invitation" page
      When I open the instruments page for the current band
      Then I see the text "Trumpet"
      And I do not see the text "Sousaphone"

    Scenario: Creating a band waits for the founder's instrument
      The founder plays one of the instruments checked. Unchecking it asks
      again.

      Given I am logged in as a board member
      When I open the band creation page
      And I fill in "Band name" with "Low Brass Band"
      Then the "Create band" button is disabled
      When I choose "Tuba" as my instrument
      Then the "Create band" button is enabled
      When I expand the "Instruments" section
      And I unselect the "Tuba" instrument
      Then the "Create band" button is disabled
      When I choose "Trombone" as my instrument
      And I click the "Create band" button
      Then I am on the "member invitation" page
      And I play "TROMBONE" in the current band

  Rule: After creating a band, the founder is prompted to invite members

    Scenario: Creation lands on the invite screen, not the empty feed
      Given I am logged in as a board member
      When I open the band creation page
      And I fill in "Band name" with "Invite Landing Band"
      And I choose "Trumpet" as my instrument
      And I click the "Create band" button
      Then I am on the "member invitation" page
      And I see the heading "Invite your band"
      And I see a shareable invitation link

    Scenario: The invite screen says how each invitation went out
      Given I am logged in as a board member
      When I open the band creation page
      And I fill in "Band name" with "Invite Channel Band"
      And I choose "Trumpet" as my instrument
      And I click the "Create band" button
      Then I am on the "member invitation" page
      When I fill in "Email or phone number" with "channel@example.com"
      And I click the "Invite" button
      Then I see the text "Invitation sent to channel@example.com by email"

  Rule: An invitation link opened while signed out says where it leads

    Someone following a link from a band chat is not signed in yet. The page
    names the band first, then asks for an email or phone number on the spot,
    and the next steps keep showing which band they are joining.

    Scenario: A signed-out visitor sees which band invites them
      Given a board member has created an invitation link for their band
      When I open the invitation link as a new user
      Then I see the heading "Test Fanfare"
      And I see the text "Sign in to accept"
      When I fill in "Email address" with "linkcontext@example.com"
      And I click the "Get code" button
      Then I am on the "verification" page
      And I see the text "To join Test Fanfare"

    Scenario: A signed-out visitor who goes home leaves the invitation link
      Following the link again brings it back.

      Given a board member has created an invitation link for their band
      When I open the invitation link as a new user
      Then I see the text "Sign in to accept"
      When I open the home page
      Then I see the heading "The app that runs your band"
      And I am on the "home" page
      When I fill in "Email address" with "linkhome@example.com"
      And I click the "Get code" button
      Then I am on the "verification" page
      And I see the text "linkhome@example.com"
      And I do not see the text "To join Test Fanfare"
      When I enter the OTP code for "linkhome@example.com"
      And I click the "Verify" button
      And I fill in "Your name" with "Alex Reed"
      And I click the "Continue" button
      Then I am on the "start" page
      When I open the invitation link
      Then I see the heading "Test Fanfare"

    Scenario: The code step shows the logo of the band it leads to
      Given a board member has created an invitation link for their band
      And their band has a logo
      When I open the invitation link as a new user
      And I fill in "Email address" with "linklogo@example.com"
      And I click the "Get code" button
      Then I am on the "verification" page
      And I see the logo of the band I am joining

  Rule: A user joining a band picks the instrument they play

    The band's link and a personal invitation show the same card. Joining
    waits for an instrument, unless the band has none yet. Somebody the band
    invited by name who opens the link sees their invitation, with its
    choices. "Not now" leaves the link, and the invitation, valid for later.

    Scenario: Accept an email invitation and choose an instrument
      An account with no band answers its invitation where it starts, beside
      the band creation and the demo.

      Given I have a pending invitation to a band
      And I am logged in as the invited user
      Then I am on the "start" page
      And I see the "Create my band" link
      And the "Join band" button is disabled
      When I choose "Trumpet" as my instrument
      And I click the "Join band" button
      Then I joined the band playing "TRUMPET"
      And I am on the "activity" page

    Scenario: A board invitation to a band without instruments joins at once
      Given I have a pending board invitation to a band without instruments
      And I am logged in as the invited user
      Then I see the text "The band has no instruments yet"
      And I do not see the "Join as a member" button
      When I click the "Join the board" button
      Then I joined the band without an instrument

    Scenario: Join a band through an invitation link
      Given a board member has created an invitation link for their band
      When I open the invitation link as a new user
      And I fill in "Email address" with "linkjoiner@example.com"
      And I click the "Get code" button
      And I enter the OTP code for "linkjoiner@example.com"
      And I click the "Verify" button
      And I fill in "Your name" with "Alex Reed"
      And I click the "Continue" button
      Then I am on the "invitation link" page
      And the "Join band" button is disabled
      When I choose "Trumpet" as my instrument
      And I click the "Join band" button
      Then I am on the "activity" page

    Scenario: Someone invited to the board who opens the link sees the invitation
      Given a board member has created an invitation link for their band
      And I have a pending board invitation to a band with a board
      And I am logged in as the invited user
      When I open the invitation link
      Then I see the text "On the board, you:"
      When I choose "Trumpet" as my instrument
      And I click the "Join as a member" button
      Then I am on the "activity" page
      And I joined the band with the role "MEMBER"

    Scenario: Someone invited by name can leave the link without answering
      The link page has no other way back to the app. The invitation stays,
      in the app.

      Given a board member has created an invitation link for their band
      And I have a pending board invitation to a band with a board
      And I am logged in as the invited user
      When I open the invitation link
      And I click the "Not now" button
      Then I am on the "start" page
      And I see the "Join the board" button

    Scenario: Leave an invitation link for later
      Given a board member has created an invitation link for their band
      And I am logged in as "linklater@example.com", who has no band
      When I open the invitation link
      And I click the "Not now" button
      Then I am on the "start" page

    Scenario: An expired invitation link is refused
      Given an expired invitation link for a band
      When I open the invitation link
      Then I see the text "This invitation link has expired"

  Rule: A board seat is taken only by accepting it

    The invitation says what the board does. The person may join as a member
    instead, unless the band has nobody on its board yet.

    Scenario: Join as a member instead of the board
      Given I have a pending board invitation to a band with a board
      And I am logged in as the invited user
      Then I see the text "On the board, you:"
      When I choose "Trumpet" as my instrument
      And I click the "Join as a member" button
      Then I joined the band with the role "MEMBER"

  Rule: Declining an invitation is final, so it asks first

    To join later, the person needs a new invitation from the band. A former
    member who declines stays a former member, with their past in the band.

    Scenario: Decline an invitation after confirming
      Given I have a pending invitation to a band
      And I am logged in as the invited user
      When I click the "Decline" button
      And I confirm the dialog
      Then I am no longer invited to the band
      And I see the text "Ask a board member to invite you with this account"
