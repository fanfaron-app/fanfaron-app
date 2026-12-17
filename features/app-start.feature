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
