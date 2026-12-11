Feature: Partial attendance (V2)

  Musicians can indicate partial availability for an event.

  Scenario: Late arrival
    Given a musician views an event
    When they respond "Present" with arrival time "21:00"
    Then the response shows "Present (arriving at 21:00)"

  Scenario: Early departure
    Given a musician views an event
    When they respond "Present" with departure time "22:00"
    Then the response shows "Present (leaving at 22:00)"

  Scenario: Per-day attendance for multi-day events
    Given a multi-day event spanning 3 days
    When a musician responds per day
    Then each day has its own attendance status

  Scenario: Partial attendance impacts playability
    Given a musician with partial attendance in a key section
    Then the playability score accounts for partial coverage
