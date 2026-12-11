Feature: Personal data export

  Anyone can download a copy of what the application stores about them, from
  the "Your data" page of the settings, without asking anyone. The file is JSON so another service can
  read it back. Two things stay out of it on purpose: files, which remain
  downloadable from the application itself, and anything personal about other
  members, so an export can never become a way around contact visibility.

  Rule: A member downloads their own data

    @member
    Scenario: Download a copy of my data
      Given I am logged in as a member
      And I navigate to my data page
      When I download my data
      Then the export file is named after the day
      And the export holds my account details
      And the export lists my bands
      And the export holds nothing about other members
      And the export holds no file contents
