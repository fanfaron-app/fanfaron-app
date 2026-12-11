Feature: GDPR compliance

  Dormant accounts are cleaned up on their own. Exporting personal data and
  closing an account are already self-service: see data-export.feature and
  account-closure.feature.

  Scenario: Inactive account cleanup
    Given a user has been inactive for over 1 year
    Then the system sends a warning email
    And the account is deleted after the grace period
