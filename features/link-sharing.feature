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
    something that no longer exists, gets the card of the app. A messaging app
    reads the card without a browser: the backend tests cover it
    (test_routers_link_preview).

  Rule: Sharing gives a short link

    The share button of an event, a piece, a setlist or an announcement gives
    a short link, the same one each time: /e/ for an event, /p/ for a piece,
    /s/ for a setlist, /a/ for an announcement, then a code. The button
    shares at once, offline too. Opening the link leads to the page for
    a member of the band, and nowhere for anyone else. The button opens the
    share sheet every time, even in a browser that never reports the end of
    a share. The link of each kind is covered by the unit tests
    (share.test.ts, test_routers_share_links).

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
