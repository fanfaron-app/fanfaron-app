Feature: Profile identity management

  Users can add, change, or remove identities (email or phone) on their profile.
  Email and phone each have their own pane; adding or changing one requires OTP
  verification, and after success the pane shows the new value.
  Removing an identity requires confirmation via a dialog.
  If the identity already belongs to another user, the two profiles are merged.

  Background:
    Given I am logged in as a board member

  Rule: Users can remove an identity when another identity exists

    The last remaining identity cannot be removed.

    Scenario: Remove phone when email is present
      Given my profile has an email and a phone number
      And I navigate to the sign-in settings
      When I open the phone line
      And I click the "Remove phone" button
      And I click the "Remove" button
      Then I do not see the text "06 12 34 56 78"
      And I am on the identity page for "phone"

    Scenario: Cannot remove last identity
      Given my profile has only an email
      And I navigate to the sign-in settings
      When I open the email line
      Then I see the text "You can change it using the form below"
      And I do not see the "Remove email" button

  Rule: Users can add and change identities via OTP verification

    Scenario: Add phone number to email-only profile
      Given my profile has only an email
      And I navigate to the sign-in settings
      When I open the phone line
      Then I am on the identity page for "phone"
      When I fill in "Enter your new phone number" with "+33699000001"
      And I click the "Send code" button
      Then I see the text "A verification code was sent to"
      When I enter the OTP code for "+33699000001"
      And I click the "Verify" button
      Then I see the text "06 99 00 00 01"

    Scenario: Change phone number
      Given my phone number is "+33699000001"
      And I navigate to the sign-in settings
      When I open the phone line
      Then I am on the identity page for "phone"
      When I fill in "Enter your new phone number" with "+33699000002"
      And I click the "Send code" button
      Then I see the text "A verification code was sent to"
      When I enter the OTP code for "+33699000002"
      And I click the "Verify" button
      Then I see the text "06 99 00 00 02"

    Scenario: Remove email when phone is present
      Given my profile has an email and a phone number
      And I navigate to the sign-in settings
      When I open the email line
      And I click the "Remove email" button
      And I click the "Remove" button
      Then I do not see the text "existing@example.com"
      And I am on the identity page for "email"

    Scenario: Add email to phone-only profile
      Given my profile has only a phone number
      And I navigate to the sign-in settings
      When I open the email line
      Then I am on the identity page for "email"
      When I fill in "Enter your new email address" with "newemail@example.com"
      And I click the "Send code" button
      Then I see the text "A verification code was sent to"
      When I enter the OTP code for "newemail@example.com"
      And I click the "Verify" button
      Then I see the text "newemail@example.com"

  Rule: Back from the code step returns to the address or number

    A mistyped address or number is fixed without leaving the page:
    going back from the code step shows the field again, with what was typed.

    Scenario Outline: The <button> button returns to the address
      Given my profile has only a phone number
      And the window is compact
      And I navigate to the sign-in settings
      When I open the email line
      And I fill in "Enter your new email address" with "typo@example.com"
      And I click the "Send code" button
      Then I see the text "A verification code was sent to"
      When I click the "<button>" button
      Then I am on the identity page for "email"
      And I do not see the text "A verification code was sent to"
      And the "Enter your new email address" field has value "typo@example.com"

      Examples:
        | button         |
        | Back           |
        | Change address |

    Scenario: The browser's back button returns to the number
      Given my profile has only an email
      And I navigate to the sign-in settings
      When I open the phone line
      And I fill in "Enter your new phone number" with "+33699000003"
      And I click the "Send code" button
      Then I see the text "A verification code was sent to"
      When I go back
      Then I am on the identity page for "phone"
      And I do not see the text "A verification code was sent to"
      And the "Enter your new phone number" field has value "+33699000003"

  Rule: Changing to an existing identity merges profiles

    When a user claims an identity that belongs to another user,
    the two profiles are merged and band memberships are absorbed.

    Scenario: Merge absorbs the other user's band memberships
      Given my profile has an email and a phone number
      And a second user with phone "+33699000099" in a band called "Merge Band"
      And I navigate to the sign-in settings
      When I open the phone line
      Then I am on the identity page for "phone"
      When I fill in "Enter your new phone number" with "+33699000099"
      And I click the "Send code" button
      Then I see the text "A verification code was sent to"
      When I enter the OTP code for "+33699000099"
      And I click the "Verify" button
      Then I see the text "06 99 00 00 99"
      When I navigate to the activity page
      Then I see the "Merge Band" entry
