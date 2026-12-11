Feature: Authentication

  Users authenticate via email/phone with an OTP code. The first code sent to
  an identifier nobody uses also creates the account, and the login page says
  so.

  Scenario: Login with email and OTP
    Given I am on the login page
    When I fill in "Email address" with "existing@example.com"
    And I click the "Get code" button
    Then I am on the "verification" page
    When I enter the OTP code for "existing@example.com"
    And I click the "Verify" button
    Then I am on the "activity" page
    And I see the heading "Activity"

  Scenario: Invalid OTP shows error
    Given I am on the login page
    When I fill in "Email address" with "invalid-otp@example.com"
    And I click the "Get code" button
    Then I am on the "verification" page
    When I enter an invalid OTP code
    And I click the "Verify" button
    Then I see the text "Invalid or expired code"

  Scenario: Invalid identifier is rejected
    Given I am on the login page
    When I fill in "Email address" with "not-a-valid-input"
    And I click the "Get code" button
    Then I see the text "Invalid email address"

  Scenario: An empty identifier is refused under the field
    Given I am on the login page
    When I click the "Get code" button
    Then I see the text "Enter your email address"
    And I am on the "home" page

  Scenario: The login page says that the first code creates the account
    Given I am on the login page
    Then I see the text "It creates your account if you don't have one."

  Scenario: Correcting a mistyped identifier from the verification page
    Given I am on the login page
    When I fill in "Email address" with "change@example.com"
    And I click the "Get code" button
    Then I am on the "verification" page
    When I click the "Change" button
    Then I am on the "home" page
    And the "Email address" field has value "change@example.com"

  Scenario Outline: The code step shows the app's logo once, at any width
    The code step on a phone is the card alone: the logo comes with it. On a
    wide screen, the panel beside the card shows it already.

    Given the window is <size>
    And I am on the login page
    When I fill in "Email address" with "logo-<size>@example.com"
    And I click the "Get code" button
    Then I am on the "verification" page
    And I see the app's logo once

    Examples:
      | size     |
      | compact  |
      | expanded |

  Scenario: The resend button starts on cooldown after a code is sent
    Given I am on the login page
    When I fill in "Email address" with "resend@example.com"
    And I click the "Get code" button
    Then I am on the "verification" page
    And the "Resend" button is disabled

  Scenario: Asking for another code too soon says how long to wait
    Given I am on the login page
    When I fill in "Email address" with "too-soon@example.com"
    And I click the "Get code" button
    Then I am on the "verification" page
    When I click the "Change" button
    And I click the "Get code" button
    Then I see the text "Too many requests. Try again in"
    And the "Get code" button is disabled

  Scenario: New user is redirected to the identity screen
    Given I am on the login page
    When I fill in "Email address" with "newuser@example.com"
    And I click the "Get code" button
    Then I am on the "verification" page
    When I enter the OTP code for "newuser@example.com"
    And I click the "Verify" button
    Then I am on the "welcome" page
    And I see the heading "Welcome!"

  Rule: The login first asks for the identifier the device most likely has

    A phone keypad has no "@", so one field cannot bring up the right keyboard
    for both. The login asks for a phone number on a touch screen and for an
    email address on a computer, or for the one the device last logged in
    with. A button switches to the other. Without SMS, only the email address
    is asked for.

    Scenario: A computer asks for an email address first
      Given I am on the login page
      Then the login asks for an email address

    @touch
    Scenario: A touch screen asks for a phone number first
      Given I am on the login page
      Then the login asks for a phone number

    Scenario: Switching to the other identifier
      Given I am on the login page
      When I click the "Use a phone number" button
      Then the login asks for a phone number
      When I click the "Use an email address" button
      Then the login asks for an email address

    @touch
    Scenario: An email address typed in the phone field moves to the email field
      Given I am on the login page
      When I fill in "Phone number" with "pasted@example.com"
      Then the login asks for an email address
      And the "Email address" field has value "pasted@example.com"

    @touch
    Scenario: A phone number that cannot exist is refused before sending
      Given I am on the login page
      When I fill in "Phone number" with "06 12"
      And I click the "Get code" button
      Then I see the text "Invalid phone number"
      And I am on the "home" page

    Scenario: The device remembers the identifier it last logged in with
      Given I am on the login page
      When I click the "Use a phone number" button
      And I fill in "Phone number" with "06 12 34 99 01"
      And I click the "Get code" button
      Then I am on the "verification" page
      When I come back to the login page later
      Then the login asks for a phone number

    @touch
    Scenario: Without SMS, only the email address is asked for
      Given SMS login is turned off
      And I am on the login page
      Then the login asks for an email address
      And I do not see the "Use a phone number" button
      When I fill in "Email address" with "06 12 34 56 78"
      And I click the "Get code" button
      Then I see the text "SMS is temporarily unavailable"

    Scenario: Without SMS, an identifier that is no email address is refused
      Given SMS login is turned off
      And I am on the login page
      When I fill in "Email address" with "not-an-email"
      And I click the "Get code" button
      Then I see the text "Invalid email address"
