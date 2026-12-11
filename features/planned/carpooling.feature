Feature: Carpooling (V2)

  Musicians can organize carpooling for events.

  Scenario: Offer seats for an event
    Given a musician views an event
    When they offer 3 seats for carpooling
    Then other musicians see the available ride

  Scenario: Join a ride
    Given a musician has offered seats
    When another musician joins the ride
    Then the available seat count decreases
    And the driver is notified
