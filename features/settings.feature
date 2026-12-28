Feature: Settings

  One settings menu holds everything a musician can set, whatever band they
  are looking at: their own settings, then one line per band they play in,
  followed by creating a band and the demo band, then the rest (about,
  signing out). A band's line
  opens that band's settings: what is the musician's own in the band, then
  the band itself, whose management is for the board. The menu looks the same
  from every band, so a page is always found in the same place.

  Rule: One settings menu for the account and every band

    @member
    Scenario: The menu lists my own settings and my bands
      Given I am logged in as a member
      And I navigate to the settings menu
      Then I see the heading "Settings"
      And I see the "Email and phone" link
      And I see the "Display" link
      And I see the "Your data" link
      When I open my band in the settings menu
      Then I see the "My preferences" link

    # Email and phone are the two ways to sign in, so they share one page. Each
    # line opens its own page to change it, at the address it always had.
    @member
    Scenario: The ways to sign in share one page
      Given I am logged in as a member
      And I navigate to the settings menu
      When I click the "Email and phone" link
      Then I am on the "sign-in settings" page
      When I open the email line
      Then I am on the "email settings" page
      When I click the back arrow
      Then I am on the "sign-in settings" page

    @member
    Scenario: An old profile address leads to the same page of the settings
      Given I am logged in as a member
      When I open the old address "/profile/email"
      Then I am on the "email settings" page

  Rule: A band's settings put the musician's own first, then the band's

    @member
    Scenario: A member sees their own entries and the roster but no board management
      Given I am logged in as a member
      And I navigate to the settings page
      Then I see the "My preferences" link
      And I see the "Membership" link
      And I see the "Musicians" link
      And I do not see the "Identity" link
      And I do not see the "Features" link
      And I do not see the "Instruments" link

    @member
    Scenario: A member cannot open a board-only page directly
      Given I am logged in as a member
      And I open the identity settings page
      Then I am on the "settings" page

    @member
    Scenario: Choose my instrument
      Given I am logged in as a member
      And I open the preferences settings page
      Then I see the heading "My preferences"
      And I see the text "My instrument"

    @member
    Scenario: Leave actions live under Membership
      Given I am logged in as a member
      And I open the membership settings page
      Then I see the heading "Membership"
      And I see the "Leave this band" button

  Rule: The menu says when a band is read-only, and its members learn why

    The board reads that the subscription expired, as it is the one who can
    renew it. The other musicians read what it means for them, and the band's
    banner tells them why. The iOS app says nothing of payment: there, the
    line reads "read-only" for everyone, and the banner only says who to ask.

    @board
    Scenario: The board sees that the subscription expired
      Given I am logged in as a board member
      And the band is read-only
      And I navigate to the settings menu
      Then my band is marked "Expired" in the settings menu

    @member
    Scenario: A member learns why the band is read-only
      Given I am logged in as a member
      And the band is read-only
      And I navigate to the settings menu
      Then my band is marked "Read-only" in the settings menu
      When I open my band in the settings menu
      Then I see the text "Its subscription has expired"

  Rule: Board members manage the band identity

    @board
    Scenario: Update name and tagline
      Given I am logged in as a board member
      And I open the identity settings page
      When I fill in "Name" with "E2E Updated Fanfare"
      And I fill in "Tagline" with "Best band in town"
      And I leave the "Tagline" field and it saves
      And I reload the page
      Then the "Name" field has value "E2E Updated Fanfare"
      And the "Tagline" field has value "Best band in town"

    @board
    Scenario: Upload and remove the logo
      Given I am logged in as a board member
      And I open the identity settings page
      Then I do not see the fanfare logo
      When I upload a test logo
      Then I see the "Crop the logo" dialog
      When I click the "Done" button
      Then I see the fanfare logo
      When I click the "Remove logo" button
      Then I do not see the fanfare logo
      When I reload the page
      Then I do not see the fanfare logo

    @board
    Scenario: A wide logo is kept whole
      A logo is cropped to the circle like an avatar, but it starts whole
      inside it: the edges it does not cover stay transparent.

      Given I am logged in as a board member
      And I open the identity settings page
      When I upload a test logo of 400 by 100 pixels
      And I click the "Done" button
      Then the fanfare logo is 400 by 400 pixels
      And the fanfare logo shows the whole picture, with transparent bands above and below

  Rule: Board members toggle features

    @board
    Scenario: Open the features page
      Given I am logged in as a board member
      And I open the sections settings page
      Then I see the heading "Features"

  Rule: Deleting the band lives in the identity danger zone

    Deletion is scheduled with a 30-day grace period, during which all pages are
    blocked, the calendar feeds go quiet, invitation links stop working, and the
    band can still be reactivated. Once the grace period is over, a nightly job
    deletes the band for good: its line-up, events, announcements, sheet music,
    expenses and every file they carry. The date shown to the members is the one
    that job acts on.

    That last step has no scenario below on purpose. It happens on a date with
    nobody clicking, so it is covered by the backend tests rather than by a
    browser.

    @board
    Scenario: Request and cancel deletion from the danger zone
      Given I am logged in as a board member
      And I open the identity settings page
      When I click the "Delete this band" button
      Then I see the text "Type"
      And the "Confirm deletion" button is disabled
      When I confirm the deletion by typing the band name
      Then the "Confirm deletion" button is enabled
      When I click the "Confirm deletion" button
      Then I see the heading "Deletion scheduled"
      And I see the text "permanently deleted on"
      And I do not see the "Events" link
      When I click the "Reactivate band" button
      Then I see the text "Band reactivated successfully"
      And I see the heading "Events"

    @board
    Scenario: A scheduled band blocks other pages
      Given I am logged in as a board member
      And I open the identity settings page
      When I click the "Delete this band" button
      And I confirm the deletion by typing the band name
      And I click the "Confirm deletion" button
      Then I see the heading "Deletion scheduled"
      When I navigate to the events page
      Then I see the heading "Deletion scheduled"
      When I click the "Reactivate band" button
      Then I see the text "Band reactivated successfully"

  Rule: Every member reaches settings from the app

    @member
    Scenario: Member sees the settings link
      Given I am logged in as a member
      And I navigate to the events page
      Then I see the "Settings" link
