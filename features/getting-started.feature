Feature: Getting started

  A new band starts empty. Its board sees a "Get started" card on the activity
  page, with the first steps that bring the band to life. Each step leads to
  its page and ticks itself once done. The card also leads to a demo band, to
  see what the app looks like once full.

  Rule: The board of a new band sees the getting started card

    On a phone the card tops the feed. On a wide screen it fills the detail
    pane, empty until an item is opened. It shows in the band's own feed only,
    not in the feed of all bands.

    The card belongs to the band, not to a board member: someone who joins the
    board of a band already running has nothing to start.

    Bands created before the card existed do not show it: they are already
    running. The demo band does not show it either: it is full already.

    Scenario: The board sees the card on a new band
      Given I am logged in as the board member of a new band
      When I open the activity page of my new band
      Then I see the heading "Get started"
      And I see the steps "Invite your musicians, Create your first event, Add sheet music, Publish an announcement"
      And I see the "See a demo band" button

    @member
    Scenario: A member does not see the card
      Given I am logged in as a member of a new band
      When I open the activity page of my new band
      Then I see the activity feed
      And I do not see the heading "Get started"

    Scenario: A band created before the card does not show it
      Given I am logged in as a board member
      When I navigate to the activity page
      Then I see the activity feed
      And I do not see the heading "Get started"

    Scenario: The demo band does not show the card
      Given I opened a demo band
      Then I see the activity feed
      And I do not see the heading "Get started"

  Rule: The steps follow the band's features

    The events, sheet music and announcements steps each go when their section
    is off.

    Scenario: A band without sheet music has no sheet music step
      Given I am logged in as the board member of a new band
      And the "Sheet music" section is off in my new band
      When I open the activity page of my new band
      Then I do not see the step "Add sheet music"

  Rule: Each step leads to its page and ticks itself once done

    A step is done for the whole band, whoever on the board did it. Inviting
    counts once a musician is invited, even before they join. Inviting another
    board member does not count: the steps are about the musicians the board
    brings in. A done step leads to the list instead of the form.

    Scenario: A step leads to its page
      Given I am logged in as the board member of a new band
      When I open the activity page of my new band
      And I click the step "Create your first event"
      Then I am on the "new event" page

    Scenario: Creating an event ticks its step
      Given I am logged in as the board member of a new band
      And my new band has an event "First rehearsal"
      When I open the activity page of my new band
      Then the step "Create your first event" is done

    Scenario: Inviting a musician ticks its step
      Given I am logged in as the board member of a new band
      When I open the activity page of my new band
      And I click the step "Invite your musicians"
      And I invite a musician with a unique email
      And I go back to the activity page
      Then the step "Invite your musicians" is done

  Rule: The navigation leads to the card while it has steps left

    The navigation holds a "Get started" entry, with the steps done so far: at
    the foot of the rail on a wide screen, at the top of the "More" sheet on a
    phone, never as a tab of its own. It leads to a page with the card. In the
    feed of all bands, it leads to the first new band that has steps left.

    Scenario: The navigation leads to the getting started page
      Given I am logged in as the board member of a new band
      When I open the activity page of my new band
      And I open "Get started" from the navigation
      Then I am on the "getting started" page
      And I see the steps "Invite your musicians, Create your first event, Add sheet music, Publish an announcement"

    Scenario: The feed of all bands has no card, but the navigation leads to it
      Given I am logged in as the board member of a new band
      When I navigate to the all-bands activity page
      Then the navigation leads to the getting started page of my new band
      And I do not see the heading "Get started"

  Rule: The card goes away once every step is done, or when closed

    Closing takes the card off the feed of the board member who closed it, on
    all their devices. The rest of the board still sees it. The navigation
    still leads to it.

    The card goes as soon as it is closed, before the server has heard. If the
    server refuses, the card comes back and a message says so.

    The card shows for 60 days after the band is created, done or not. A band
    that never takes a step, say because it never posts announcements, would
    otherwise keep it for good. A step left undone, or a section turned on
    later, does not bring it back past that.

    Scenario: The card goes away once every step is done
      Given I am logged in as the board member of a new band
      And every getting started step is done in my new band
      When I open the activity page of my new band
      Then I see the activity feed
      And I do not see the heading "Get started"

    Scenario: A board member closes the card
      Given I am logged in as the board member of a new band
      When I open the activity page of my new band
      And I close the getting started card
      And I reload the page
      Then the navigation leads to the getting started page of my new band
      And I see the activity feed
      And I do not see the heading "Get started"

    Scenario: The card goes before the server has heard
      Given I am logged in as the board member of a new band
      And the server holds back closing the getting started card
      When I open the activity page of my new band
      And I close the getting started card
      Then the getting started card is gone while the server has not answered

    Scenario: The card comes back when the server refuses to close it
      Given I am logged in as the board member of a new band
      And the server refuses to close the getting started card
      When I open the activity page of my new band
      And I close the getting started card
      And the server answers
      Then I see the heading "Get started"
      And I see the text "Connection error"
