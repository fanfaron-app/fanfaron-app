Feature: Public calendar of a band

  A band publishes its public events on its own website through a calendar
  feed. Only the confirmed events marked public are in it, with their name,
  their dates and their place. The description, the notes, the attendance and
  anything else the band keeps for itself never are: they often hold a meeting
  time, a phone number or a contact.

  The feed belongs to the band, not to a musician. Handing it out shows nothing
  more than what it holds, unlike a musician's band feed, whose address opens
  every event of the band.

  Whoever may edit an event decides whether it is public. A new event starts
  public when its type is one the audience comes to: busking, a festival or a
  contract. A contract that is a private party is then made private by hand. A
  rehearsal, a residency, volunteering, an inter-band event and an event with no
  type start private. Either can be changed on any event. When the public
  calendar arrives, the events still to come follow the same rule, and the past
  ones stay private: nobody on the board has looked at them.

  Rule: An event starts public or private from its type

    Which types start public is covered by the unit tests (eventTypes.test.ts).

    @board
    Scenario: A busking event starts public
      Given I am logged in as a board member
      And I navigate to the new event page
      When I select "Busking" in the event type dropdown
      Then the "Public" switch is on

    @board
    Scenario: A rehearsal starts private
      Given I am logged in as a board member
      And I navigate to the new event page
      When I select "Rehearsal" in the event type dropdown
      Then the "Public" switch is off

    @board
    Scenario: The board makes a private party private
      Given I am logged in as a board member
      And there is a confirmed public contract "Wedding Party"
      When I open the edit page of "Wedding Party"
      And I switch off "Public"
      Then the public feed of the band does not hold "Wedding Party"

  Rule: The public feed holds the confirmed public events and nothing private

    The backend tests cover what the feed leaves out (test_routers_calendar).

    Scenario: The description and the notes stay out of the feed
      Given there is a confirmed public event "Street Parade" described as "Meet at 2:15 pm, call 06 39 98 12 34"
      When I open the public feed of the band
      Then the feed holds "Street Parade"
      And the feed does not hold "06 39 98 12 34"

  Rule: Every musician sees which events are public

    @member
    Scenario: A public event says so on its page
      Given I am logged in as a member
      And there is a confirmed public event "Street Parade" at "Place du Marché"
      And I navigate to the events page
      When I open the event "Street Parade"
      Then I see the text "Public event"

  Rule: Every musician finds the public address

    The address is meant to be published: there is nothing to reset. A band
    that stops publishing makes its events private, and the feed empties.

    @member
    Scenario: The public address serves the confirmed public events
      Given there is a confirmed public event "Street Parade" at "Place du Marché"
      And there is a confirmed private event "Saturday Rehearsal"
      And I am logged in as a member
      And I open the calendar settings page
      When I copy the public address
      And a website opens the copied address
      Then the feed holds "Street Parade"
      And the feed holds "Place du Marché"
      And the feed does not hold "Saturday Rehearsal"
