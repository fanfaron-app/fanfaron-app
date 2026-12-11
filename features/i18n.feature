Feature: Internationalization

  The application supports multiple languages. The language holds for the
  account: another device opens in it, and the notifications are written in
  it. It is picked with the theme in the display settings of the settings
  menu. The screens that cannot reach the settings offer it at their foot: the pages
  seen without an account (sign-in, code, invitation, about and legal pages)
  and the screens of a new account that has no band yet: one button shows the
  language in use and opens the list of languages, each written in its own
  language. Only a browser offers it there: the native app follows the phone's
  language.

  Scenario: Language selector in the display settings
    Given I am logged in as a board member
    And I navigate to the display settings
    Then I see the text "Language"
    And the "Language" combobox reads "English"

  Scenario: Switch to French
    Given I am logged in as a board member
    And I navigate to the display settings
    When I select "Français" from the "Language" combobox
    Then I see the heading "Paramètres"
    And I see the text "Langue"

  Scenario: Choose the language before signing in
    Given I am on the login page
    Then the "Language" combobox reads "English"
    When I select "Français" from the "Language" combobox
    Then I see the text "Il crée votre compte"
    When I reload the page
    Then I see the text "Il crée votre compte"

  Scenario: Choose the language on the welcome screen
    Given I am on the login page
    When I fill in "Email address" with "i18n-welcome@example.com"
    And I click the "Get code" button
    And I enter the OTP code for "i18n-welcome@example.com"
    And I click the "Verify" button
    Then I am on the "welcome" page
    When I select "Français" from the "Language" combobox
    Then I see the heading "Bienvenue !"
