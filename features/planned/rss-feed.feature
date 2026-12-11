Feature: RSS feed (V2)

  Bands can expose an RSS feed of their events.

  Scenario: RSS feed contains upcoming events
    Given a fanfare with published events
    When I access the RSS feed URL
    Then the feed contains upcoming events in RSS format

  Scenario: RSS feed updates when events change
    Given a fanfare with an RSS feed
    When a new event is created
    Then the RSS feed includes the new event
