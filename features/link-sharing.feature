Feature: Sharing links

  Musicians send each other links to events, pieces, setlists and
  announcements, mostly in messaging apps. A link is short, and the card a messaging app shows for it
  says what it leads to. Opening it leads to the page, through the login when
  needed.

  Rule: The card of a link says what it leads to

    A messaging app reads a link without signing in. Its card shows the
    event, piece, setlist or announcement the link leads to and its band.
    Whoever holds the link was sent it: links cannot be guessed. The card
    shows nothing more than the title, the date and place of an event, the
    composer of a piece, the size of a setlist, the day of an announcement,
    and the band with its logo. The text of an announcement is written for
    the band and stays out of the card. Dates read in the
    Paris time zone, as the bands are French. A link to anything else, or to
    something that no longer exists, gets the card of the app.

    Scenario: The card of an event link shows the event
      Given there is an event "Summer Parade" on 2099-08-15 at 20:00 UTC
      When a messaging app reads the link to the event "Summer Parade"
      Then the card title is "Summer Parade · Saturday, August 15, 2099, 10:00 PM"
      And the card text is "Test Fanfare"

    Scenario: The card of a piece link shows the piece
      Given there is a piece "Night Train"
      And the piece "Night Train" is by "Jimmy Forrest"
      When a messaging app reads the link to the piece "Night Train"
      Then the card title is "Night Train, Jimmy Forrest"
      And the card text is "Sheet music of Test Fanfare"

    Scenario: The card of a setlist link shows the setlist
      Given I have a setlist "Carnival" with tunes "Night Train, Caravan"
      When a messaging app reads the link to the setlist "Carnival"
      Then the card title is "Carnival"
      And the card text is "Setlist of Test Fanfare · 2 tunes"

    @board
    Scenario: The card of an announcement link shows its title only
      Given there is an announcement "Rehearsal moved"
      When a messaging app reads the link to the announcement "Rehearsal moved"
      Then the card title is "Rehearsal moved"
      And the card does not show "Rehearsal moved details"

    Scenario: The card of a link to something gone shows the app
      When a messaging app reads a link to an event that does not exist
      Then the card title is "Fanfaron.app"

  Rule: Sharing gives a short link

    The share button of an event, a piece, a setlist or an announcement gives
    a short link, the same one each time: /e/ for an event, /p/ for a piece,
    /s/ for a setlist, /a/ for an announcement, then a code. Each one gets its code when it is made, so the
    button shares at once, offline too. Opening the link leads to the page for
    a member of the band, and nowhere for anyone else. The button opens the
    share sheet every time, even in a browser that never reports the end of
    a share.

    @board
    Scenario: Share an event and open its short link
      Given there is an event "Summer Parade"
      And I am logged in as a board member
      And I navigate to the events page
      When I open the event "Summer Parade"
      And I share it
      Then the shared link is a short link to the event
      When I open the shared link
      Then I see the heading "Summer Parade"

    @board
    Scenario: Share a piece while offline
      Given there is a piece "Night Train"
      And I am logged in as a board member
      And I navigate to the sheet music page
      And I open the piece "Night Train"
      And I can read the piece's parts
      When I go offline
      And I share it
      Then the shared link is a short link to the piece

    @board
    Scenario: Share a setlist
      Given I have a setlist "Carnival" with tunes "Night Train, Caravan"
      And I am logged in as a board member
      When I open the setlist "Carnival"
      And I share it
      Then the shared link is a short link to the setlist

    @board
    Scenario: Share an announcement and open its short link
      Given there is an announcement "Rehearsal moved"
      And I navigate to the announcements page
      When I open the announcement "Rehearsal moved"
      And I share it
      Then the shared link is a short link to the announcement
      When I open the shared link
      Then I see the heading "Rehearsal moved"

    # Firefox for Android: https://bugzilla.mozilla.org/show_bug.cgi?id=2063832
    @board
    Scenario: Share again in a browser that never reports the end of a share
      Given there is an event "Summer Parade"
      And my browser never reports the end of a share
      And I navigate to the events page
      When I open the event "Summer Parade"
      And I tap share
      And I tap share again after closing the sheet
      And I tap share again after closing the sheet
      Then the share sheet opened 3 times with the short link of the event
      And no message about the link shows

    @board
    Scenario: A double tap on share opens one share sheet
      Given there is an event "Summer Parade"
      And my browser never reports the end of a share
      And I navigate to the events page
      When I open the event "Summer Parade"
      And I tap share twice quickly
      Then the share sheet opened 1 times with the short link of the event
      And no message about the link shows

    Scenario: A short link of another band leads nowhere
      Given there is a short link to an event of another band
      And I am logged in as a member
      When I open that short link
      Then I see the text "This page does not exist"

  Rule: After the login, a link opens the page it leads to

    Someone who opens a link while logged out logs in, then lands on the page
    the link leads to rather than on the home page. Only a page of the app is
    kept this way. The same goes for a session that ends while a page is open:
    the login leads back to that page, for the same account only.

    Scenario: Log in from a link to an event
      Given there is an event "Summer Parade"
      And I am logged out
      When I open the link to the event "Summer Parade"
      And I log in as "existing@example.com"
      Then I see the heading "Summer Parade"

    Scenario: Log in again after the session ended
      Given there is an event "Summer Parade"
      And I navigate to the events page
      And I open the event "Summer Parade"
      When my session ends
      And I go to "Sheet music" in the navigation
      And I log in as "existing@example.com"
      Then I see the heading "Sheet music"
