Feature: Starting the app

  The app's code has to arrive before it can draw anything: seconds on a slow
  network at the first visit, and a moment on a slow phone even when the code is
  on the device. Until then the app shows its logo on the night blue of its
  icon, rather than a blank page.

  @member
  Scenario: The app shows its logo while its code arrives
    Given I am logged in as a member
    And the app's code is slow to arrive
    When I open the sheet music page
    Then I see the loading screen
    When the app's code arrives
    Then the app is running
    And the loading screen is gone

  @member
  Scenario: The app asks for the session while its code arrives
    Given I am logged in as a member
    And the app's code is slow to arrive
    When I open the sheet music page
    Then the app has asked for the session
    When the app's code arrives
    Then the app is running
    And the app asked for the session and its settings once each

  @member
  Scenario: The app says when it cannot start
    Given I am logged in as a member
    And the app's code cannot arrive
    When I open the sheet music page
    Then I see the text "Fanfaron.app couldn't start. Check your connection, then reload."
    And I see the "Reload" button
