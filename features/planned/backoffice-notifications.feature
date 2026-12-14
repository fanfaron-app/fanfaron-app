Feature: Notification catalogue in the backoffice

  The team sees every push notification the app sends, as it sees every mail.
  For each one, the backoffice tells:
  - what triggers it;
  - who receives it;
  - the category that mutes it, or that it is always sent;
  - how long the app waits before it sends it, if it waits;
  - its title and text in each language, with made-up values.

  The catalogue is the one the app takes its notification texts from, so it
  cannot fall behind the code. A backend test checks that no notification is
  missing from it.

  Rule: The team sees every notification and its trigger

    Scenario: Every notification is listed
      Given I am logged in to the backoffice
      When I open the "Notifications" page
      Then I see every notification the app sends, with its trigger and its recipients

    Scenario: A notification is shown in the language picked
      Given I am logged in to the backoffice
      And I open the "Notifications" page
      When I pick the notification "New piece" and the language "Deutsch"
      Then I see its title and its text in German, with made-up values

    Scenario: A notification that cannot be muted says so
      Given I am logged in to the backoffice
      When I open the "Notifications" page
      Then the notification "Role changed" says it is always sent
