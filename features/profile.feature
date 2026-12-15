@profile
Feature: Profile

  Users can view and edit their profile, manage their avatar, and logout.
  Under a finger, the avatar offers to take a photo or to choose a picture;
  the app asks in the system's own sheet. With a mouse, the avatar offers the
  same choice when the computer has a camera, and the photo is taken in the
  page. Without a camera, a mouse picks a file at once.

  Whatever its source, the picture is cropped to the circle before it is
  saved. It starts centred and fills the circle; the musician can move it and
  zoom in. A photo taken in the page goes straight to the crop, which offers
  to take it again.

  Background:
    Given I am logged in as a board member

  Scenario: Update name
    Given I navigate to the profile page
    When I fill in "Name" with "Updated Test Name"
    And I leave the "Name" field and it saves
    And I reload the page
    Then the "Name" field has value "Updated Test Name"

  Scenario: Upload avatar
    Given I navigate to the profile page
    Then I do not see the user avatar
    When I upload a test avatar
    Then I see the "Crop the photo" dialog
    When I click the "Done" button
    Then I see the user avatar

  Scenario: The avatar is a square that the picture fills
    Given I navigate to the profile page
    When I upload a test avatar of 800 by 600 pixels
    And I click the "Done" button
    Then my avatar is 512 by 512 pixels

  Scenario: Zooming in crops the avatar closer
    Given I navigate to the profile page
    When I upload a test avatar of 800 by 600 pixels
    And I zoom the picture to 2
    And I click the "Done" button
    Then my avatar is 300 by 300 pixels

  Scenario: Cancelling the crop keeps the avatar as it was
    Given I navigate to the profile page
    When I upload a test avatar
    And I click the "Cancel" button
    Then I do not see the user avatar

  Scenario: Delete avatar
    Given I navigate to the profile page
    And I upload a test avatar
    And I click the "Done" button
    When I click the "Remove avatar" button
    Then I do not see the user avatar

  Scenario: Removing the avatar waits for the server
    Given I navigate to the profile page
    And I upload a test avatar
    And I click the "Done" button
    And the server holds back avatar removals
    When I click the "Remove avatar" button
    Then the "Remove avatar" button waits for the server
    When the server answers
    Then I do not see the user avatar

  @touch
  Scenario: Under a finger, the avatar offers to take a photo
    Given I navigate to the profile page
    When I tap my avatar
    Then I see the "Take a photo" button
    And I see the "Choose a picture" button
    When I take a photo for my avatar
    And I click the "Done" button
    Then I see the user avatar

  Scenario: With a mouse and no camera, the avatar opens the file picker at once
    Given my computer has no camera
    And I navigate to the profile page
    When I click my avatar
    Then the file picker opens

  Scenario: With a mouse and a camera, the avatar takes a photo in the page
    Given my computer has a camera
    And I navigate to the profile page
    When I click my avatar
    Then I see the "Take a photo" button
    And I see the "Choose a picture" button
    When I click the "Take a photo" button
    And I click the "Take the photo" button
    Then I see the "Crop the photo" dialog
    When I click the "Retake" button
    And I click the "Take the photo" button
    And I click the "Done" button
    Then I see the user avatar

  Scenario: With two cameras, the camera picked is kept for the next photo
    Given my computer has two cameras, "Integrated Camera" and "Integrated IR Camera"
    And I navigate to the profile page
    When I click my avatar
    And I click the "Take a photo" button
    Then the camera "Integrated Camera" is chosen
    When I pick the camera "Integrated IR Camera"
    Then the camera "Integrated IR Camera" is chosen
    When I close the photo dialog
    And I click my avatar
    And I click the "Take a photo" button
    Then the camera "Integrated IR Camera" is chosen

  Scenario: A blocked camera still lets the musician choose a picture
    Given my computer has a camera that the browser blocks
    And I navigate to the profile page
    When I click my avatar
    And I click the "Take a photo" button
    Then I see the text "Allow the camera in your browser settings"
    When I choose a picture instead of the photo
    Then the file picker opens

  Scenario: Logout redirects to login page
    Given I navigate to the profile page
    When I click the "Logout" button
    Then I am on the "home" page

  Scenario: Logout waits for the server
    Given I navigate to the profile page
    And the server holds back logouts
    When I click the "Logout" button
    Then the "Logout" button waits for the server
    When the server answers
    Then I am on the "home" page
